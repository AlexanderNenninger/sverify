# Upstream bugs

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

Bugs and surprising behaviours sverify found in the projects it builds on, from [`docs/upstream/bugs/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/upstream/bugs) ([the format](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bug.schema.json), [the prefixes](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/README.md)).


# DataFusion


## DF-1: `EXCEPT ALL` is planned as a left anti join, which loses multiplicities


<span class="lg-dot lg-dot-open">filed</span> DataFusion 51 bug


`EXCEPT ALL` is planned as a left anti join, which loses multiplicities.

Reproduction:

- `[1,1,2,3] EXCEPT ALL [1,3]` gives `[2]`, not `[1,2]` (DuckDB `setops/test_pg_union.test:339,350`)

How sverify handles it:

- Frontend no longer used (#264)

Status: filed [\#12956](https://github.com/apache/datafusion/issues/12956), open; reproduces on 55.0.0 and main still plans a left anti join; fix PR [\#25742](https://github.com/apache/datafusion/pull/25742) closed unmerged

See: upstream <https://github.com/apache/datafusion/issues/12956>, <https://github.com/apache/datafusion/pull/25742>; pull requests [\#264](https://github.com/AlexanderNenninger/sverify/pull/264).

Found by replay, FACTS S6.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, datafusion core 55.1.0: repro on 51.0.0 and 55.0.0 (latest PyPI); main read at ee55effccc


## DF-2: `FETCH FIRST n ROWS ONLY` is dropped: the plan has no limit


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 52.0.0


`FETCH FIRST n ROWS ONLY` is dropped: the plan has no limit.

Reproduction:

- DuckDB `parser/fetch_first.test`

How sverify handles it:

- Frontend no longer used (#264)

Status: fixed upstream in 52.0.0 ([\#17716](https://github.com/apache/datafusion/issues/17716), PR [\#18691](https://github.com/apache/datafusion/pull/18691)): `FETCH` is now refused

See: upstream <https://github.com/apache/datafusion/issues/17716>, <https://github.com/apache/datafusion/pull/18691>; pull requests [\#264](https://github.com/AlexanderNenninger/sverify/pull/264).

Found by FACTS S6.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, datafusion core 55.1.0: 51.0.0 drops FETCH, 55.0.0 refuses it; 52.0.0 tag contains c89cb70


## DF-3: The Substrait producer drops `DISTINCT` and `FILTER (WHERE …)` of a window aggregate: \`COUNT(DISTINCT s) …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 56.0.0 (unreleased)


The Substrait producer drops `DISTINCT` and `FILTER (WHERE …)` of a window aggregate: `COUNT(DISTINCT s) OVER (…)` counts every row.

Reproduction:

- DuckDB `window/test_window_distinct.test:76`

How sverify handles it:

- Frontend no longer used (#264)

Status: filed [\#22661](https://github.com/apache/datafusion/issues/22661), closed; fixed on main by [\#22664](https://github.com/apache/datafusion/pull/22664), on branch-56 for 56.0.0 (unreleased, [\#24461](https://github.com/apache/datafusion/issues/24461)); reproduces on 55.0.0, the latest release (crates.io 55.2.0).

See: upstream <https://github.com/apache/datafusion/issues/22661>, <https://github.com/apache/datafusion/pull/22664>, <https://github.com/apache/datafusion/issues/24461>; pull requests [\#264](https://github.com/AlexanderNenninger/sverify/pull/264).

Found by FACTS S6.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: reproduces on 51.0.0 and 55.0.0; fix on main and branch-56, no release yet
- Checked 2026-11-07 against datafusion 55.0.0: triage: release and issue state checked


## DF-4: `GROUP BY k, k` writes two grouping expressions, and the projection above reads the aggregate's columns …


<span class="lg-dot lg-dot-open">filed</span> DataFusion 51 bug


`GROUP BY k, k` writes two grouping expressions, and the projection above reads the aggregate's columns shifted by one. On main (since \#23468) the key is written once but referenced twice in the grouping, and the round trip is still wrong.

Reproduction:

- DuckDB `aggregate/group/test_group_by.test:149`

Status: filed [\#27058](https://github.com/apache/datafusion/issues/27058), open; fix PR [\#27073](https://github.com/apache/datafusion/pull/27073) open. Reproduces on 55.0.0; on main [\#23468](https://github.com/apache/datafusion/pull/23468) shares the repeated key in `grouping_expressions` but still references it twice, so the round trip stays wrong

See: upstream <https://github.com/apache/datafusion/issues/27058>, <https://github.com/apache/datafusion/pull/27073>.

Found by FACTS S6.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: reproduces on 51.0.0 and 55.0.0; main read at ee55effccc, not run


## DF-5: `SELECT *` of a `NATURAL JOIN` keeps both copies of the join columns


<span class="lg-dot lg-dot-closed">not a bug</span> DataFusion 51 bug


`SELECT *` of a `NATURAL JOIN` keeps both copies of the join columns.

Reproduction:

- DuckDB `catalog/case_insensitive_using.test:123-138`

How sverify handles it:

- Frontend no longer used (#264)

Status: not a bug: DataFusion keeps quoted identifiers case-sensitive (`enable_ident_normalization`), so `"hello"` and `"HELLO"` share no column

See: pull requests [\#264](https://github.com/AlexanderNenninger/sverify/pull/264).

Found by FACTS S6.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: same on 51.0.0 and 55.0.0


## DF-6: The Substrait producer writes `FROM (VALUES …)` as an empty virtual table: the rows are dropped


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 55.0.0


The Substrait producer writes `FROM (VALUES …)` as an empty virtual table: the rows are dropped.

Reproduction:

- any `SELECT * FROM (VALUES (1), (2))`

How sverify handles it:

- Frontend no longer used (#264)

Status: fixed upstream in 55.0.0 ([\#23608](https://github.com/apache/datafusion/issues/23608), PR [\#23672](https://github.com/apache/datafusion/pull/23672)): the producer writes the rows to `expressions`

See: upstream <https://github.com/apache/datafusion/issues/23608>, <https://github.com/apache/datafusion/pull/23672>; pull requests [\#264](https://github.com/AlexanderNenninger/sverify/pull/264).

Found by FACTS S3.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: 51.0.0 writes no `expressions`, 55.0.0 writes 2 rows


## DF-7: SQL decimal literals beyond double precision are read as doubles: \`100000000000000000000 \> …


<span class="lg-dot lg-dot-closed">not a bug</span> DataFusion 51 bug


SQL decimal literals beyond double precision are read as doubles: `100000000000000000000 > 99999999999999999999.99999` is false. Possibly intended.

Reproduction:

- DuckDB `cast/decimal_float_cast.test:10`

Status: not a bug: `datafusion.sql_parser.parse_float_as_decimal` defaults to false; [\#14612](https://github.com/apache/datafusion/issues/14612) (open) proposes flipping it

See: upstream <https://github.com/apache/datafusion/issues/14612>.

Found by FACTS S4.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, datafusion core 55.1.0: same on 51.0.0 and 55.0.0


## DF-8: The Substrait producer encodes grouping sets against the spec: the extra column is a bitmask where the …


<span class="lg-dot lg-dot-open">filed</span> DataFusion 51 bug


The Substrait producer encodes grouping sets against the spec: the extra column is a bitmask where the spec says the grouping set's index, and the grouping expressions are laid out differently.

Reproduction:

- TPC-DS q27/q36 (#229)

How sverify handles it:

- Grouping sets come through the SQLGlot lift instead (M2)

Status: filed [\#25208](https://github.com/apache/datafusion/issues/25208) (bitmask), open, fix PR [\#25527](https://github.com/apache/datafusion/pull/25527) closed unmerged; the layout ([\#17910](https://github.com/apache/datafusion/issues/17910)) is fixed on main by [\#23468](https://github.com/apache/datafusion/pull/23468), for 56.0.0 (unreleased)

See: issues [\#229](https://github.com/AlexanderNenninger/sverify/issues/229); upstream <https://github.com/apache/datafusion/issues/25208>, <https://github.com/apache/datafusion/issues/17910>, <https://github.com/apache/datafusion/pull/25527>, <https://github.com/apache/datafusion/pull/23468>.

Found by pi3, \#229.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: reproduces on 51.0.0 and 55.0.0 (bitmask and layout)


## DF-9: The Substrait producer registers no proper extension URNs (placeholder references)


<span class="lg-dot lg-dot-open">filed</span> DataFusion 51 bug


The Substrait producer registers no proper extension URNs (placeholder references).

Reproduction:

- any plan with a function

How sverify handles it:

- Not needed anymore

Status: filed [\#11545](https://github.com/apache/datafusion/issues/11545), open; reproduces on 55.0.0 and main still writes `u32::MAX` references

See: issues [\#231](https://github.com/AlexanderNenninger/sverify/issues/231); upstream <https://github.com/apache/datafusion/issues/11545>.

Found by \#231 findings.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: reproduces on 51.0.0 and 55.0.0


## DF-10: The Substrait consumer doesn't know Substrait's `shift_left`/`shift_right`


<span class="lg-dot lg-dot-open">filed</span> DataFusion 51 bug


The Substrait consumer doesn't know Substrait's `shift_left`/`shift_right`.

Reproduction:

- a plan calling them, run through `from_substrait_plan`

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: filed [\#27059](https://github.com/apache/datafusion/issues/27059), open; consumer fix PR [\#27072](https://github.com/apache/datafusion/pull/27072) open. Reproduces on 55.0.0 and main

See: upstream <https://github.com/apache/datafusion/issues/27059>, <https://github.com/apache/datafusion/pull/27072>; pull requests [\#215](https://github.com/AlexanderNenninger/sverify/pull/215).

Found by \#215.

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, substrait 0.37.1, datafusion core 55.1.0: reproduces on 51.0.0 and 55.0.0; main read at ee55effccc


## DF-11: `NTILE(k)` computes `⌊i · min(k, n) / n⌋ + 1`, which spreads the larger buckets out; the SQL standard (and …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 54.0.0


`NTILE(k)` computes `⌊i · min(k, n) / n⌋ + 1`, which spreads the larger buckets out; the SQL standard (and DuckDB, Spark, Snowflake, PostgreSQL) puts the `n % k` larger buckets first.

Reproduction:

- `select ntile(4) over (order by i) from (values (0),(1),(2),(3),(4),(5),(6),(7),(8),(9)) t(i)` gives `1 1 1 2 2 3 3 3 4 4`; the standard gives `1 1 1 2 2 2 3 3 4 4` (DataFusion 51.0.0)

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: fixed upstream in 54.0.0 ([\#22049](https://github.com/apache/datafusion/issues/22049), PR [\#22051](https://github.com/apache/datafusion/pull/22051))

See: upstream <https://github.com/apache/datafusion/issues/22049>, <https://github.com/apache/datafusion/pull/22051>.

Found by M2 (ntile).

- Checked 2026-11-03 against datafusion 55.0.0: against the latest releases
- Checked 2026-11-04 against datafusion 55.0.0, datafusion core 55.1.0: 51.0.0 wrong, 55.0.0 right; 54.0.0 tag contains 2bf1db5


## DF-12: The Substrait consumer was said to lose table qualifiers at a `UNION ALL`, so the duplicate column names …


<span class="lg-dot lg-dot-closed">unverified</span> DataFusion 51 bug


The Substrait consumer was said to lose table qualifiers at a `UNION ALL`, so the duplicate column names broke a later join.

Reproduction:

- Substrait plans (Lean's `--write`) of `select u.k, u.x, c.z from (select k, x from a union all select k, y from b) u join c on u.k = c.k`, of a union of two joins under a join, and of `(select k from a union all select k from a) u join a on u.k = a.k`, run through `datafusion.substrait.Consumer`: all give the rows DuckDB gives (51.0.0 and 55.0.0).

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Not reproduced on 51.0.0 or 55.0.0: plans with a `UNION ALL` under a join, of joins and of one table with itself, all ran correctly through the Substrait consumer. Recorded because the checker split delta plans into union-free terms for it (`Rel.terms`) until \#1158.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: consumer repros of three union-under-join plans; none fails
- Checked 2026-11-08 against datafusion 55.0.0: consumer repros of three union-under-join plans; none fails


## DF-13: Doubles compare by `f64::total_cmp`: on 51.0.0 `-0.0 < 0.0` and the two zeros are two groups; on 51.0.0 …


<span class="lg-dot lg-dot-closed">duplicate</span> DataFusion 51 bug


Doubles compare by `f64::total_cmp`: on 51.0.0 `-0.0 < 0.0` and the two zeros are two groups; on 51.0.0 and 55.0.0 a NaN and a negative NaN (or two NaN payloads) are different values in `DISTINCT`, grouping and joins. The reference has one zero and one NaN (D10).

Reproduction:

- `select (-0.0) = 0.0, (-0.0) < 0.0` gives `false, true` on 51.0.0, `true, false` on 55.0.0.
- `select k, count(*) from (values (0.0), (-0.0)) t(k) group by k` gives two groups on 51.0.0, one on 55.0.0.
- `select count(distinct v) from (values (cast('NaN' as double)), (-cast('NaN' as double))) t(v)` gives `2` on both.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Covered by [apache/datafusion#26138](https://github.com/apache/datafusion/issues/26138) (open, the epic for `-0.0` and NaN keys) and the open issue \#26091 (`-NaN = NaN`). The zero sign is fixed by 55.0.0 (`-0.0 = 0.0` is TRUE and they group together); NaN signs and payloads still count as different values.

See: upstream <https://github.com/apache/datafusion/issues/26138>, <https://github.com/apache/datafusion/pull/26091>.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Reproduces on 55.0.0. apache/datafusion#26138 and \#26091 (an issue, not a PR) are open and cover it.


## DF-14: Integer `+`, `-`, `*` and `SUM` of `BIGINT` wrap around silently past 64 bits (and `INT` past 32); the …


<span class="lg-dot lg-dot-closed">duplicate</span> DataFusion 51 bug


Integer `+`, `-`, `*` and `SUM` of `BIGINT` wrap around silently past 64 bits (and `INT` past 32); the reference raises.

Reproduction:

- `select 9223372036854775807 + cast(1 as bigint), cast(2147483647 as int) + cast(1 as int)` gives `-9223372036854775808, -2147483648`.
- `select cast(9223372036854775807 as bigint) * 2` gives `-2`.
- `select sum(v) from (values (9223372036854775807), (1)) t(v)` gives `-9223372036854775808`.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Covered by [apache/datafusion#3520](https://github.com/apache/datafusion/issues/3520) (open, overflow handling for the integer types). Reproduces on 55.0.0.

See: issues [\#24](https://github.com/AlexanderNenninger/sverify/issues/24), [\#202](https://github.com/AlexanderNenninger/sverify/issues/202); upstream <https://github.com/apache/datafusion/issues/3520>.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Still wraps on 55.0.0. apache/datafusion#3520 is open; \#17539 (open) is the more active thread for overflow errors, and \#26648 covers DECIMAL sums. Nothing new to comment.


## DF-15: Grouped `MIN` and `MAX` of doubles start from `±f64::MAX`: a group of `+inf` values has `MIN` …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 56.0.0


Grouped `MIN` and `MAX` of doubles start from `±f64::MAX`: a group of `+inf` values has `MIN` `1.7976931348623157e308`. Grouped `MAX` of `{NaN, 1.0}` is `1.0`, though ungrouped `MAX` of the same values is NaN under DataFusion's own order.

Reproduction:

- `select k, min(v), max(v) from (values (1, cast('inf' as double)), (1, cast('inf' as double))) t(k, v) group by k` gives `1, 1.7976931348623157e308, inf`.
- `select k, min(v), max(v) from (values (1, cast('NaN' as double)), (1, 1.0)) t(k, v) group by k` gives `1, 1.0, 1.0`; `select min(v), max(v) from (values (cast('NaN' as double)), (1.0)) t(v)` gives `1.0, NaN`.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Fixed in DataFusion 56.0.0 by [apache/datafusion#24433](https://github.com/apache/datafusion/pull/24433): grouped `MIN`/`MAX` of floats compare in IEEE total order and start from NaN (read in `min_max.rs` at the 56.0.0 tag). datafusion-python 55.0.0 still reproduces; 56.0.0 was not run.

See: issues [\#371](https://github.com/AlexanderNenninger/sverify/issues/371); upstream <https://github.com/apache/datafusion/pull/24433>.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repros; apache/datafusion searched (#24432 closed)
- Checked 2026-11-08 against datafusion 55.0.0: SQL repros; apache/datafusion searched (#24432 closed)
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Still wrong on datafusion-python 55.0.0. Fixed in DataFusion 56.0.0 by apache/datafusion#24433, read in `min_max.rs` at the 56.0.0 tag (IEEE total order, starting from NaN); 55.3.0 has the old code. A 55.x backport was asked for in \#27461 (closed). Not run on 56.0.0: no Python package yet.


## DF-16: `SUM` and `AVG` of doubles over a sliding frame subtract the value that leaves the frame, so once an …


<span class="lg-dot lg-dot-closed">duplicate</span> DataFusion 51 bug


`SUM` and `AVG` of doubles over a sliding frame subtract the value that leaves the frame, so once an infinity is in the running sum it stays: the frames after it are `inf` (or NaN) though their values are finite.

Reproduction:

- `select v, sum(v) over (order by i rows between 1 preceding and current row) from (values (1, 1e308), (2, 1e308), (3, 1.0), (4, 1.0)) t(i, v)` gives `1e308, inf, inf, inf`; the frames' sums are `1e308, inf, 1e308, 2.0`. `avg` gives `inf` likewise.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Covered by [apache/datafusion#26222](https://github.com/apache/datafusion/issues/26222) (open), with the open PR \#26784. Reproduces on 55.0.0.

See: upstream <https://github.com/apache/datafusion/issues/26222>, <https://github.com/apache/datafusion/pull/26784>.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Still sums `1e308, inf, inf, inf` on 55.0.0. apache/datafusion#26222 and its open PR \#26784 handle inputs that are already infinite or NaN; this repro has finite inputs only and overflows the running sum, which \#26784 says it leaves unresolved. Worth the comment.


## DF-17: [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) to a week, month, quarter or year computes in nanoseconds, so a `Timestamp(Microsecond)` …


<span class="lg-dot lg-dot-open">confirmed</span> DataFusion 51 bug


[date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) to a week, month, quarter or year computes in nanoseconds, so a `Timestamp(Microsecond)` outside ±2⁶³ ns (before 1677 or after 2262) gives a wrong date on 51.0.0 and an error on 55.0.0, though Arrow represents it. Timestamp literals are cast to nanoseconds and fail there too.

Reproduction:

- `select date_trunc('month', arrow_cast('2300-06-15T00:00:00', 'Timestamp(Microsecond, None)'))` gives `1715-11-01` on 51.0.0 and `Timestamp 10428048000000000 out of range` on 55.0.0; `date_part('year', …)` of it is `2300`.
- `select cast('2300-06-15 00:00:00' as timestamp)` fails: `Overflow converting 2300-06-15 00:00:00 to Nanosecond`.

How sverify handles it:

- The reference does not follow DataFusion: its calendar covers the years 0001 to 9999 on every engine (D32, `core/Sverify/Core/Time.lean`), and DataFusion is no longer an engine (U-2026-11-09-drop-datafusion).

Status: Reproduces on 55.0.0, the latest release, which fails where 51.0.0 gave a wrong date. No open issue: \#25129 and \#25432 (closed) fixed other [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) paths. Main not checked.

See: files [`core/Sverify/Core/Time.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Time.lean), [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/engine.py), [`python/src/sverify/sql/core/_base.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql/core/_base.py).

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: SQL repros; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Reproduces on 55.0.0 (month, and day). On main, hour and day without a time zone truncate in the input's unit (#25498); week, month, quarter and year still convert to nanoseconds and fail. No duplicate; related: \#22262.


## DF-18: `translate` maps grapheme clusters, so a combining mark stays with its base character: \`translate('ée', …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 55.0.0


`translate` maps grapheme clusters, so a combining mark stays with its base character: `translate('ée', 'e', 'x')` is `'éx'`. PostgreSQL and DuckDB map code points.

Reproduction:

- `select translate('ée', 'e', 'x')` gives `'éx'` on 51.0.0 and `'x́x'` on 55.0.0.

How sverify handles it:

- `translate` is not modelled (`core/Sverify/Core/Text.lean`, \#60); modelling it per code point is planned.

Status: Fixed upstream ([apache/datafusion#21060](https://github.com/apache/datafusion/issues/21060), PR [\#21405](https://github.com/apache/datafusion/pull/21405), merged 2026-04-09): `translate` uses code points on 55.0.0.

See: issues [\#60](https://github.com/AlexanderNenninger/sverify/issues/60); upstream <https://github.com/apache/datafusion/issues/21060>, <https://github.com/apache/datafusion/pull/21405>; files [`core/Sverify/Core/Text.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Text.lean), [`python/src/sverify/ibis_substrait/strings.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/strings.py).

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repro; 51.0.0 wrong, 55.0.0 right
- Checked 2026-11-08 against datafusion 55.0.0: SQL repro; 51.0.0 wrong, 55.0.0 right


## DF-19: An inner join whose condition has an `=` between two columns of the same input, next to the real key (\`a.k …


<span class="lg-dot lg-dot-closed">duplicate</span> DataFusion 51 bug


An inner join whose condition has an `=` between two columns of the same input, next to the real key (`a.k = b.k AND a.k = a.x`), fails in the Substrait consumer: it takes every `=` conjunct for an equi-join key pair without checking which side each column comes from. The SQL runs.

Reproduction:

- The Substrait plan (Lean's `--write`) of `select count(*) from a join b on a.k = b.k and a.k = a.x` fails with `type_coercion caused by Schema error: No field named a.x. Valid fields are b.k, b.y.` (55.0.0; 51.0.0 `FieldNotFound`).

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Covered by the open, approved PR [apache/datafusion#27192](https://github.com/apache/datafusion/pull/27192), which keeps same-input join predicates as filters; it has no linked issue. Reproduces on 55.0.0; main still has the bug until that PR merges.

See: issues [\#98](https://github.com/AlexanderNenninger/sverify/issues/98); upstream <https://github.com/apache/datafusion/pull/27192>.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: consumer repro; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: consumer repro; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Not re-run. Main's `join_rel.rs` still takes the same-input equality for a key; open PR apache/datafusion#27192 (approved, updated 2026-11-30) keeps same-input join predicates as filters.


## DF-20: The Substrait consumer refuses a `ListElement` direct reference (\`Direct reference with types other than …


<span class="lg-dot lg-dot-open">confirmed</span> DataFusion 51 bug


The Substrait consumer refuses a `ListElement` direct reference (`Direct reference with types other than StructField is not supported`), so a plan cannot index a list; and on 51.0.0 `cardinality([])` is NULL, where the reference (and 55.0.0) give 0.

Reproduction:

- The Substrait plan (Lean's `--write`) of `select [k, x][2] from a` fails: `This feature is not implemented: Direct reference with types other than StructField is not supported` (51.0.0 and 55.0.0).
- `select cardinality(make_array())` gives NULL on 51.0.0, `0` on 55.0.0.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Reproduces on 55.0.0, the latest release (`not implemented`). [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality) of an empty list is fixed by 55.0.0 (`0`). No upstream issue found. Main not checked.

See: issues [\#94](https://github.com/AlexanderNenninger/sverify/issues/94).

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: consumer and SQL repros; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: consumer and SQL repros; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Not re-run; main's `consumer/expr/field_reference.rs` still handles only `StructField`. No duplicate. The `cardinality([])` half is gone: 55.0.0 returns 0.


## DF-21: Substrait's `variance` and `std_dev` aggregates, with the `distribution` option for sample or population, …


<span class="lg-dot lg-dot-open">confirmed</span> DataFusion 51 bug


Substrait's `variance` and `std_dev` aggregates, with the `distribution` option for sample or population, are not supported by the Substrait consumer, which knows DataFusion's own `var_pop`, `var_samp`, `stddev_pop` and `stddev_samp`.

Reproduction:

- The Substrait plan (Lean's `--write`) of `select var_pop(v), var_samp(v) from f` fails: `Aggregate function variance is not supported: function anchor = 503` (51.0.0 and 55.0.0).

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Reproduces on 55.0.0, the latest release. No upstream issue found. Main not checked.

See: issues [\#54](https://github.com/AlexanderNenninger/sverify/issues/54).

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: consumer repro; apache/datafusion searched
- Checked 2026-11-08 against datafusion 55.0.0: consumer repro; apache/datafusion searched
- Checked 2026-11-30 against datafusion 55.0.0, datafusion (Rust) 56.0.0: Not re-run; main's `aggregate_function.rs` looks functions up by Substrait name, and DataFusion has no `variance` or `std_dev` name. No duplicate; precedent: \#27059, fixed by \#27072.


## DF-22: A `UNION ALL` gives record batches whose schemas differ in nullability (and, for a recursive CTE, in …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DataFusion 51 bug fixed in 55.0.0


A `UNION ALL` gives record batches whose schemas differ in nullability (and, for a recursive CTE, in column names), and `DataFrame.to_arrow_table()` fails to concatenate them: `Schema at index 1 was different`.

Reproduction:

- `ctx.sql('select 1 as a union all select null').to_arrow_table()` fails on 51.0.0 (`a: int64 not null vs a: int64`) and works on 55.0.0.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: Fixed upstream: on 55.0.0 `DataFrame.to_arrow_table()` concatenates the batches.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: datafusion-python repro; 51.0.0 fails, 55.0.0 works
- Checked 2026-11-08 against datafusion 55.0.0: datafusion-python repro; 51.0.0 fails, 55.0.0 works


## DF-23: `substr(s, start, n)` with a negative [start](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.start) counts from left of the first character, where the reference …


<span class="lg-dot lg-dot-closed">not a bug</span> DataFusion 51 bug


`substr(s, start, n)` with a negative [start](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.start) counts from left of the first character, where the reference (and DuckDB) count a negative start from the end.

Reproduction:

- `select substr('hello', -1, 3)` gives `'h'` (51.0.0 and 55.0.0); DuckDB gives `'o'`.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: not a bug: DataFusion's `substr` follows PostgreSQL, where a start below 1 is left of the beginning (Substrait's `negative_start` = `LEFT_OF_BEGINNING`).

See: issues [\#209](https://github.com/AlexanderNenninger/sverify/issues/209).

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repro
- Checked 2026-11-08 against datafusion 55.0.0: SQL repro


## DF-24: `AVG` of integers is a double; the reference's `AggFn.iavg` has an integer result


<span class="lg-dot lg-dot-closed">not a bug</span> DataFusion 51 bug


`AVG` of integers is a double; the reference's `AggFn.iavg` has an integer result.

Reproduction:

- `select arrow_typeof(avg(v)) from (values (1), (2)) t(v)` gives `Float64` (51.0.0 and 55.0.0).

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: not a bug: a typing choice. SQL leaves `AVG`'s result type to the implementation (PostgreSQL gives `numeric`, DuckDB a `DOUBLE`), and DataFusion gives `Float64`.

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repro
- Checked 2026-11-08 against datafusion 55.0.0: SQL repro


## DF-25: `round(x, d)` of a double computes `round(x · 10ᵈ) / 10ᵈ`, which differs from DuckDB's `round` where \`x · …


<span class="lg-dot lg-dot-closed">not a bug</span> DataFusion 51 bug


`round(x, d)` of a double computes `round(x · 10ᵈ) / 10ᵈ`, which differs from DuckDB's `round` where `x · 10ᵈ` is inexact.

Reproduction:

- `select round(1.005, 2)` gives `1.0` (51.0.0 and 55.0.0); DuckDB gives `1.01`.

How sverify handles it:

- None: sverify no longer runs DataFusion. The entry records the bug.

Status: not a bug: a different rounding rule. DataFusion rounds `x · 10ᵈ` as a double; DuckDB rounds the decimal digits of `x` (#335).

See: issues [\#335](https://github.com/AlexanderNenninger/sverify/issues/335).

Found by audit of DataFusion's limits on the shared path (2026-11-08).

- Checked 2026-11-08 against datafusion 51.0.0: SQL repro
- Checked 2026-11-08 against datafusion 55.0.0: SQL repro


# DuckDB


## DD-1: `levenshtein` counts bytes, not code points, on non-ASCII text, and `reverse` works on grapheme clusters


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0 bug fixed in 2.0.1 (unreleased; in the 2.0.1 and 2.1.0 nightlies)


`levenshtein` counts bytes, not code points, on non-ASCII text, and `reverse` works on grapheme clusters. Possibly intended: check the docs before filing.

Reproduction:

- `levenshtein('é', 'e')`

How sverify handles it:

- sverify raises "non-ASCII text differs between engines" for these on non-ASCII text (#195, `Dialect.ascii_only`). The guard stays after the fix: Lean's evaluator follows Rust's strings and does not evaluate these functions on non-ASCII text (`core/Sverify/Core/Text.lean`), so the guard is the reference's limit, not DuckDB's workaround alone.

Status: `levenshtein`: filed [\#25113](https://github.com/duckdb/duckdb/issues/25113), closed 2026-10-28 as fixed on main by [\#27619](https://github.com/duckdb/duckdb/pull/27619) and backported to v2.0-cyanoptera; 2.0.0, the latest release, still counts bytes. `reverse`: not a bug, it reverses grapheme clusters on purpose.

See: upstream <https://github.com/duckdb/duckdb/issues/25113>, <https://github.com/duckdb/duckdb/pull/27619>; pull requests [\#195](https://github.com/AlexanderNenninger/sverify/pull/195).

Found by \#195.

- Checked 2026-11-03 against duckdb 2.0.0: against the latest releases
- Checked 2026-11-04 against duckdb 2.0.0: also nightlies 2.0.1.dev2610291258 and 2.1.0.dev2610310630, which give 1
- Checked 2026-11-04 against duckdb 2.0.0: reverse pass: levenshtein's DP runs over bytes (extension/core_functions/scalar/string/levenshtein.cpp#L15-L60), reverse over grapheme clusters (extension/core_functions/scalar/string/reverse.cpp#L24-L29); the text docs say 'single-character edits'; no upstream test covers either on non-ASCII text
- Checked 2026-11-07 against duckdb 2.0.0: triage: release and issue state checked


## DD-2: [error()](../reference/types.Issue.md#sverify.types.Issue.error) with a message built by `concat` shows a NULL argument as an empty string


<span class="lg-dot lg-dot-closed">not a bug</span> DuckDB 2.0 bug


[error()](../reference/types.Issue.md#sverify.types.Issue.error) with a message built by `concat` shows a NULL argument as an empty string. That's `concat`'s documented NULL handling.

Reproduction:

- `error(concat('x: ', NULL))`

How sverify handles it:

- Guards keep NULL out of the error branch (#255)

Status: not a bug: the docs say `concat` skips `NULL` inputs; same on 2.0.0 and the 2.0.1/2.1.0 nightlies.

See: facts [duckdb-null-concat](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-null-concat); pull requests [\#255](https://github.com/AlexanderNenninger/sverify/pull/255).

Found by \#255.

- Checked 2026-11-03 against duckdb 2.0.0: against the latest releases
- Checked 2026-11-04 against duckdb 2.0.0: also nightlies 2.0.1.dev2610291258 and 2.1.0.dev2610310630
- Checked 2026-11-04 against duckdb 2.0.0: reverse pass: concat skips NULLs (src/function/scalar/string/concat.cpp#L40-L70), as the docs state (sql/functions/text#concatvalue-); pinned by test/sql/function/string/test_concat.test#L68-L72


## DD-3: `VAR_POP` and `STDDEV_POP` of a single NaN are `0.0`, not NaN; with a second value they are NaN


<span class="lg-dot lg-dot-open">filed</span> DuckDB 2.0 bug


`VAR_POP` and `STDDEV_POP` of a single NaN are `0.0`, not NaN; with a second value they are NaN. IEEE and every other engine propagate the NaN.

Reproduction:

- `select var_pop(x) from (values ('nan'::double)) t(x)` gives `0.0`

How sverify handles it:

- The SQL writer returns NaN when an input is NaN (#54, [Dialect.var_nan](../reference/sql.Dialect.md#sverify.sql.Dialect.var_nan), [Dialect.nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through)) on every dialect, unless the engine's profile states its `agg.var` `stat_algo` row without the shim: Spark's, whose own `VAR_*` gives NaN (spark-var-pop-one-nan). Polars's own `var` and `std` give NaN from 2.2.0 (polars-var-pop-one-nan-2), so its row has no shim. Under `semantics="duckdb"` DuckDB runs the user's own SQL, without that guard: the checker refuses a population variance whose argument may be NaN or infinite (`Epsilon.ownStatistics`, \#6362).

Status: filed [\#28329](https://github.com/duckdb/duckdb/issues/28329), open (reproduced); fix [\#28344](https://github.com/duckdb/duckdb/pull/28344) open. Reproduces on 2.0.0 and the 2.0.1.dev2610291258 and 2.1.0.dev2610310630 nightlies.

See: issues [\#54](https://github.com/AlexanderNenninger/sverify/issues/54), [\#6362](https://github.com/AlexanderNenninger/sverify/issues/6362); upstream <https://github.com/duckdb/duckdb/issues/28329>, <https://github.com/duckdb/duckdb/pull/28344>; files [`SubstraitLean/EngineTables.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/EngineTables.lean), [`SubstraitLean/OwnRaises.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/SubstraitLean/OwnRaises.lean), [`engines/polars/src/sverify_polars/shims.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/shims.py), [`python/src/sverify/sql/core/_base.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql/core/_base.py).

Found by \#54.

- Checked 2026-11-03 against duckdb 2.0.0: against the latest releases
- Checked 2026-11-04 against duckdb 2.0.0: also nightlies 2.0.1.dev2610291258 and 2.1.0.dev2610310630
- Checked 2026-11-04 against duckdb 2.0.0: reverse pass: VarPop/STDDevPop Finalize returns count \> 1 ? dsquared / count : 0, so a single NaN gives 0 (extension/core_functions/include/core_functions/aggregate/algebraic/stddev.hpp#L93-L123); probe select var_pop(x), stddev_pop(x) from (values ('nan'::double)) t(x) gives (0.0, 0.0); the var_pop docs are silent on one value and NaN; no upstream test


## DD-4: `read_parquet` trusts a file's min/max statistics for doubles, which Parquet writers compute without NaN


<span class="lg-dot lg-dot-open">filed</span> DuckDB 2.0 bug


`read_parquet` trusts a file's min/max statistics for doubles, which Parquet writers compute without NaN. Comparisons are folded from them and row groups skipped, though DuckDB orders NaN above every double: NaN rows go missing or compare wrongly.

Reproduction:

- A Parquet file of `x = [0.5, NaN]` written by pyarrow 26 (min = max = 0.5): `select x <= 100.0 from read_parquet(f)` is TRUE for the NaN, `... where x > 100.0` counts 0 rows, `select max(x)` gives 0.5.

How sverify handles it:

- A [Scan](../reference/engines.Scan.md#sverify.engines.Scan) reads doubles raw (ruling 411, \#3683) and passes `can_have_nan = true` to `read_parquet`, so DuckDB does not trust the statistics' min and max of a double. Spark's native scan reads each double through `nanvl(x, x)`, which returns `x` and through which Spark pushes no filter to the statistics.

Status: filed [\#25521](https://github.com/duckdb/duckdb/issues/25521), open (reproduced); reproduces on 2.0.0 and the 2.0.1/2.1.0 nightlies. Main adds an opt-in `parquet_can_have_nan` setting ([\#27969](https://github.com/duckdb/duckdb/pull/27969)); the default still trusts the statistics. The wrong `max(x)` is new since 1.5 (1.4.1 gives NaN). The Parquet docs document the `can_have_nan` option (default `false`), with which the reader accounts for NaN in a column's min/max statistics (https://duckdb.org/docs/2.0/data/parquet/overview#parameters): the wrong results under the default are documented behaviour, and the report should cite the option.

See: issues [\#173](https://github.com/AlexanderNenninger/sverify/issues/173); upstream <https://github.com/duckdb/duckdb/issues/25521>, <https://github.com/duckdb/duckdb/pull/27969>; files [`python/tests/test_io_native.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_native.py), [`docs/how-it-works.md`](../design/how-it-works.md).

Found by \#173.

- Checked 2026-11-03 against duckdb 2.0.0: against the latest releases
- Checked 2026-11-04 against duckdb 2.0.0, pyarrow 26.0.1: also nightlies 2.0.1.dev2610291258 and 2.1.0.dev2610310630
- Checked 2026-11-04 against duckdb 2.0.0: reverse pass: float stats are trusted unless nan_count != 0 or can_have_nan (extension/parquet/parquet_statistics.cpp#L90-L117, \#L518-L527; default false at extension/parquet/include/parquet_reader.hpp#L302). The docs state can_have_nan's default and effect (data/parquet/overview#parameters), so the default path is documented; test/sql/copy/parquet/parquet_nan.test#L14-L37 pins only can_have_nan := true


## DD-5: DuckDB exports `HUGEINT` and `UHUGEINT` to Arrow as `decimal128(38, 0)` without a range check


<span class="lg-dot lg-dot-open">filed</span> DuckDB 2.0 bug


DuckDB exports `HUGEINT` and `UHUGEINT` to Arrow as `decimal128(38, 0)` without a range check. A `UHUGEINT` of 2^127 or more arrives as a negative decimal (the maximum as -1), and positive values of 10^38 or more are decimals Arrow's validation rejects (pyarrow 26.0.1 accepts -2^127). Nothing raises.

Reproduction:

- ``` python
  import duckdb
  duckdb.sql("SELECT '340282366920938463463374607431768211455'::UHUGEINT AS u, '170141183460469231731687303715884105727'::HUGEINT AS h").to_arrow_table().to_pylist()
  ```

- observed: `[{'u': Decimal('-1'), 'h': Decimal('170141183460469231731687303715884105727')}]`, and `validate(full=True)` of `h` raises "Decimal value … does not fit in precision of decimal128(38, 0)".

How sverify handles it:

- sverify has no 128-bit integers. The replay harness (`sverify_dev.slt`) mirrors a `HUGEINT` or `UHUGEINT` column through Arrow only when all its values are below 10^38 in magnitude, which export exactly, and refuses the table otherwise, or when the column is nested (#618)

Status: known upstream: [duckdb-python#568](https://github.com/duckdb/duckdb-python/issues/568) (UHUGEINT \>= 2^127 negative), open, untriaged; the lossy decimal mapping is deliberate ([duckdb-python#104](https://github.com/duckdb/duckdb-python/issues/104)). The HUGEINT \>= 10^38 half has no issue. Reproduces on 2.0.0 and the 2.0.1/2.1.0 nightlies; `arrow_converter.cpp` unchanged on main (02aa9fa).

See: issues [\#618](https://github.com/AlexanderNenninger/sverify/issues/618); upstream <https://github.com/duckdb/duckdb-python/issues/568>; files [`python/tools/sverify_dev/slt.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/slt.py), [`python/tests/test_slt.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_slt.py).

Found by the characterization pipeline's round 3 (DuckDB's `uhugeint_try_cast.test` L115 replayed through `sverify_dev.slt`).

- Checked 2026-11-04 against duckdb 2.0.0: Python client 2.0.0, pyarrow from the repository's lock
- Checked 2026-11-04 against duckdb 2.0.0, pyarrow 26.0.1: also nightlies 2.0.1.dev2610291258 and 2.1.0.dev2610310630


## DD-6: [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) on `FLOAT` return a value that is none of their arguments when the winner is `-0.0` …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in the release after 2.0.1 (unreleased; on main since duckdb#29101)


[least](../reference/sql.Dialect.md#sverify.sql.Dialect.least) and [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) on `FLOAT` return a value that is none of their arguments when the winner is `-0.0` or a negative NaN: they compare sort keys and decode the winner from its key, which encodes both zeros alike and every NaN as the positive quiet NaN. So `least(-0.0::FLOAT, -0.0::FLOAT)` is `+0.0`. On `DOUBLE` they keep the argument (`least(-0.0, -0.0)` is `-0.0`, `least(-0.0, 0.0)` is `-0.0`), so the two widths disagree.

Reproduction:

- `SELECT signbit(least(-0.0::FLOAT, -0.0::FLOAT)), signbit(least(-0.0::DOUBLE, -0.0::DOUBLE))` gives `false, true`.
- `SELECT signbit(-'nan'::FLOAT), signbit(least(-'nan'::FLOAT, -'nan'::FLOAT)), signbit(least(-'nan'::DOUBLE, -'nan'::DOUBLE))` gives `true, false, true`.
- The same from table columns: `CREATE TABLE t AS SELECT -0.0::FLOAT f, -0.0::FLOAT g, -0.0::DOUBLE d, -0.0::DOUBLE e; SELECT signbit(least(f, g)), signbit(least(d, e)) FROM t` gives `false, true`. (`least(f, f)` is simplified to `f` and keeps the sign.)

How sverify handles it:

- No effect on sverify's results: the reference has one zero and one NaN, and sverify's SQL normalises `-0.0` to `0.0` (duckdb-R14, duckdb-float-signs).

Status: Fixed on main by [duckdb#29101](https://github.com/duckdb/duckdb/pull/29101) (merged 2026-11-20): `FLOAT` now goes through `LeastGreatestFunction<float>`, which copies the winning argument as `DOUBLE` does, so both the zero sign (in its tests) and a NaN's sign (read in `least.cpp` on main, not run) are kept. Not yet released: 2.0.1 and the 2.0.2 nightly, from the v2.0 branch, still reproduce.

See: facts [duckdb-float-signs](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-float-signs); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/duckdb/duckdb/pull/29101>; files [`python/tools/sverify_dev/probe.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/probe.py), [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/replay/probes.json).

Found by characterization pipeline round 4 probe (#444), from round 2's source reading.

- Checked 2026-11-04 against duckdb 2.0.0: probe on the pinned release; main not checked
- Checked 2026-11-04 against duckdb nightly: upstream-verify session: reproduces on both nightly builds
- Checked 2026-11-04 against duckdb 2.0.0: reverse pass: FLOAT least/greatest go through SortKeyLeastGreatest (extension/core_functions/scalar/generic/least.cpp#L81-L110, \#L267-L296); the numeric docs are silent on signed zero and NaN; test_least_greatest.test has no -0.0 or NaN case
- Checked 2026-11-07 against duckdb 2.0.0, duckdb main d4eea3f208: triage: repro run on 2.0.0; main read; duckdb/duckdb searched
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, duckdb main 06afe9150a: Still on 2.0.1 and both nightlies, which predate the fix or come from the v2.0 branch. Fixed on main by duckdb#29101 (merged 2026-11-20): `FLOAT` takes `LeastGreatestFunction<float>`, which copies the winning argument as for `DOUBLE`; its test expects `LEAST(-0.0::FLOAT, 0.0::FLOAT)` to be `-0.0`. The NaN sign follows from the same copy, read in `least.cpp` on main; no PyPI build from main carries it yet, so not run.


## DD-7: A `CASE` whose later `WHEN` is a constant expression that raises fails while planning, even when no row …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


A `CASE` whose later `WHEN` is a constant expression that raises fails while planning, even when no row reaches that `WHEN`: on a table where every row takes the first branch, and on an empty table. The optimizer's `CASE` simplification evaluates every foldable `WHEN` with `ExpressionExecutor::EvaluateScalar`, which throws, where constant folding uses `TryEvaluateScalar` and leaves a failing expression to run time.

At run time `CASE` is lazy (a raising `ELSE` on rows that never reach it does not raise), so the plan-time fold is the one place where a `CASE` branch is evaluated eagerly.

Reproduction:

- `CREATE TABLE t AS SELECT 1 x; SELECT CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END FROM t;` raises `Invalid Input Error: Division by zero in expression (1 // 0)`. The same over `CREATE TABLE t (x INTEGER)` (no rows), and `EXPLAIN` of it, raise too; `WHEN 'a'::INTEGER = 1` raises `Conversion Error: Could not convert string 'a' to INT32`.
- For contrast, `SELECT CASE WHEN x > 0 THEN 1 ELSE 1 // 0 END FROM t` returns 1.

How sverify handles it:

- No workaround yet: duckdb-exec-short-circuit records it for the evaluation-order analysis (#604). The fix upstream would be `TryEvaluateScalar` in `CaseSimplificationRule::Apply`, keeping the `WHEN` when folding fails (https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/rule/case_simplification.cpp#L15-L46).
- Since D21 (docs/core-semantics.md, \#609) the reference itself raises on a constant subexpression that raises, in any CASE branch and on an empty table too (`Rel.constIssues`), so DuckDB's plan-time fold (DD-7) no longer breaks a verified plan's no-error guarantee: such a plan is not verified error-free.
- Since 2.0.1 this bug is history: the reference's raise on a constant that raises rests on Polars, which evaluates a constant `when` branch once for the query (engines/polars/facts/polars-raising-constant.json), and on D21's own reason, that a raise depending on no data needs no precondition (ruling 303).

Status: Fixed on main by [\#27300](https://github.com/duckdb/duckdb/pull/27300) and [\#27619](https://github.com/duckdb/duckdb/pull/27619) (the `CASE` simplification uses `TryEvaluateScalar`), backported to v2.0-cyanoptera; released in 2.0.1, and 2.0.0 still raises.

See: facts [duckdb-exec-short-circuit](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-short-circuit); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444), [\#604](https://github.com/AlexanderNenninger/sverify/issues/604); upstream <https://github.com/duckdb/duckdb/pull/27300>, <https://github.com/duckdb/duckdb/pull/27619>; files [`python/tools/sverify_dev/probe.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/probe.py), [`engines/duckdb/replay/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/replay/probes.json).

Found by characterization pipeline round 4 probe (#444), from round 2's source reading.

- Checked 2026-11-04 against duckdb 2.0.0: probe on the pinned release; main not checked
- Checked 2026-11-04 against duckdb nightly: upstream-verify session: fixed in the nightly builds; no release has the fix yet
- Checked 2026-11-04 against duckdb 2.0.0: reverse pass: case_simplification.cpp#L15-L46 evaluates a foldable WHEN with EvaluateScalar; the CASE docs (https://duckdb.org/docs/2.0/sql/expressions/case) are silent; no upstream test has a raising constant WHEN (test/optimizer/case_simplification.test#L1-L34)
- Checked 2026-11-07 against duckdb 2.0.0: triage: repro run on 2.0.0
- Checked 2026-11-20 against duckdb 2.0.1: released: the repro no longer raises; the CASE is lazy (#2045)


## DD-8: The documentation, not the engine: the numeric functions page …


<span class="lg-dot lg-dot-open">filed</span> DuckDB 2.0.0 bug


The documentation, not the engine: the numeric functions page (https://duckdb.org/docs/2.0/sql/functions/numeric.html, "Division and Modulo Operators") says "Integer division (`//`), modulo (`%`), and `INTERVAL / 0` throw an `Invalid Input Error` on division by zero instead of returning `NULL`." For FLOAT and DOUBLE, `%` by zero is NaN under the default `ieee_floating_point_ops`: `%` of floats binds `BindBinaryFloatingPoint<ModuloOperator>` (https://github.com/duckdb/duckdb/blob/v2.0.0/src/function/scalar/operator/arithmetic.cpp#L1452-L1469), which runs `std::fmod` without a zero check.

On the same page, the function `fmod` is documented as floored (true: `fmod(-7.5, 2)` is 0.5), while `%` on doubles is C's truncating `fmod` (`-7.5::DOUBLE % 2` is -1.5), and the page never says so: the C name and the operator behave oppositely without a word.

Suggested fix: "modulo (`%`) of integers and decimals", and a sentence that `%` on FLOAT and DOUBLE truncates (C's `fmod`) while the function `fmod` floors.

Reproduction:

- `SELECT 1.0::DOUBLE % 0, 0.0::DOUBLE % 0, 1.0::FLOAT % 0` gives `nan, nan, nan`; `SELECT 1::INTEGER % 0` raises `Invalid Input Error`.
- `SELECT -7.5::DOUBLE % 2, fmod(-7.5, 2)` gives `-1.5, 0.5`.

How sverify handles it:

- No effect on sverify's results: its DuckDB SQL guards a zero divisor of `%` on doubles and writes NaN and ±inf out (duckdb-R15-double-modulus).

Status: Filed as [duckdb/duckdb-web#7936](https://github.com/duckdb/duckdb-web/issues/7936) on 2026-11-30, one issue with DD-9; this entry is its part on `%` by zero on FLOAT/DOUBLE and `%` truncating on doubles. Reproduces on 2.0.1 and the 2.0.2 and 2.1.0 nightlies; the page is unchanged on duckdb-web main (940c8fb5c3).

See: facts [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-double-modulus); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/duckdb/duckdb-web/issues/7936>.

Found by characterization pipeline reverse pass (#444): the docs read against duckdb-R15-double-modulus.

- Checked 2026-11-04 against duckdb 2.0.0: probe on the pinned release and the 2.0 docs; main and the nightly docs not checked
- Checked 2026-11-07 against duckdb 2.0.0, duckdb-web main cab31bd0: triage: repro run on 2.0.0; docs source read on main
- Checked 2026-11-30 against duckdb 2.0.1, duckdb-web main 940c8fb5: Reproduces on 2.0.1 and both nightlies. `docs/2.0/sql/functions/numeric.md` line 46 on duckdb-web main still says `%` throws; the sentence is longer than when the entry quoted it. No issue found.
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.1.0.dev2611161157, duckdb-web main 940c8fb5c3: Report drafted and filed (duckdb-web#7936); repro `repros/DD-8-9.py` run on 2.0.1, 2.0.2.dev2611230823 and 2.1.0.dev2611161157.


## DD-9: The documentation, not the engine: the numeric functions page …


<span class="lg-dot lg-dot-open">filed</span> DuckDB 2.0.0 bug


The documentation, not the engine: the numeric functions page (https://duckdb.org/docs/2.0/sql/functions/numeric.html, the operator table and the `pow`/`power` entries) shows `3 ** 4` → `81`, `3 ^ 4` → `81`, `pow(2, 3)` → `8` and `power(2, 3)` → `8`, and never states the result type. The result is always DOUBLE: the function has one signature, `(DOUBLE, DOUBLE) -> DOUBLE` (https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/scalar/math/numeric.cpp#L1402-L1408). The same page prints DOUBLE results as `1.0` (`fmod(5, 2)`), so the integer-looking examples suggest an integer power.

Suggested fix: show `81.0` and `8.0`, and say the result is DOUBLE: integer arguments convert, so a BIGINT above 2^53 loses digits and nothing checks integer overflow.

Reproduction:

- `SELECT 3 ** 4, typeof(3 ** 4), pow(2, 3), typeof(pow(2, 3))` gives `81.0, DOUBLE, 8.0, DOUBLE`.

How sverify handles it:

- No effect on sverify's results: its DuckDB SQL never calls `POWER` for an integer power and writes it out as checked BIGINT multiplication (duckdb-int-pow).

Status: Filed as [duckdb/duckdb-web#7936](https://github.com/duckdb/duckdb-web/issues/7936) on 2026-11-30, one issue with DD-8; this entry is its part on the `**`/`pow` result type. Reproduces on 2.0.1 and the 2.0.2 and 2.1.0 nightlies; the page is unchanged on duckdb-web main (940c8fb5c3).

See: facts [duckdb-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-int-pow); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/duckdb/duckdb-web/issues/7936>; files [`engines/duckdb/src/sverify_duckdb/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py).

Found by characterization pipeline reverse pass (#444): the docs read against duckdb-int-pow.

- Checked 2026-11-04 against duckdb 2.0.0: probe on the pinned release and the 2.0 docs; main and the nightly docs not checked
- Checked 2026-11-07 against duckdb 2.0.0, duckdb-web main cab31bd0: triage: repro run on 2.0.0; docs source read on main
- Checked 2026-11-30 against duckdb 2.0.1, duckdb-web main 940c8fb5: Reproduces on 2.0.1 and both nightlies; the page still shows `81` and `8` with no result type. No issue found.
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.1.0.dev2611161157, duckdb-web main 940c8fb5c3: Report drafted and filed (duckdb-web#7936); repro `repros/DD-8-9.py` run on 2.0.1, 2.0.2.dev2611230823 and 2.1.0.dev2611161157.


## DD-10: `CastBigintToFloating` …


<span class="lg-dot lg-dot-closed">unverified</span> DuckDB 2.0.0 bug


`CastBigintToFloating` (https://github.com/duckdb/duckdb/blob/v2.0.0/src/common/types/hugeint.cpp#L458-L469) computes a negative value as `-REAL_T(UINT64_MAX - lower) - 1`, which rounds twice in `REAL_T`, so the result can be one unit in the last place from the correctly rounded one. `BIGINT` to `DOUBLE` of the same value is correct.

It reaches `avg` of integers: the sum is a `HUGEINT`, and every path that casts it to `DOUBLE` inherits the error for a negative sum of magnitude 2^53 and above.

Reproduction:

- `SELECT (-9007199254740994)::HUGEINT::DOUBLE, (-9007199254740994)::BIGINT::DOUBLE` gives `-9007199254740992.0` and `-9007199254740994.0`. The mean of one value shows it: `SELECT avg(v) FROM (SELECT -9007199254740994::BIGINT v)` gives `-9007199254740992.0`, grouped and ungrouped, where the value is a double.

How sverify handles it:

- None needed in the SQL sverify writes (it casts the sum to `BIGINT` first, `dialect.py`, [int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg)). The DuckDB profile's model of `avg` allows for it through the fact's bound (12d-2).

Status: Reproduces on 2.0.0 (Python wheel) on arm64 macOS; read in the source at v2.0.0. Not checked against the latest release or main, and the duckdb/duckdb issues were not searched.

See: facts [duckdb-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-avg-int); issues [\#1608](https://github.com/AlexanderNenninger/sverify/issues/1608); files [`engines/duckdb/probes/avg_int_shapes.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/probes/avg_int_shapes.py).

Found by worker 8 (#1608 item 12, 12d), ruling 74; engines/duckdb/probes/avg_int_shapes.py, 'negative sum' pool.

- Checked 2026-11-18 against duckdb 2.0.0: probe on arm64 macOS and x86-64 Linux; the source read at v2.0.0


## DD-11: An ungrouped `avg` of integers is rewritten to `SUM / COUNT` in doubles (`AvgRewriteRule`, …


<span class="lg-dot lg-dot-closed">unverified</span> DuckDB 2.0.0 bug


An ungrouped `avg` of integers is rewritten to `SUM / COUNT` in doubles (`AvgRewriteRule`, https://github.com/duckdb/duckdb/blob/v2.0.0/src/optimizer/aggregate_function_rewriter.cpp#L70-L172), while a grouped or window `avg` keeps the native finalize, `long double(sum) / long double(count)` (https://github.com/duckdb/duckdb/blob/v2.0.0/extension/core_functions/aggregate/algebraic/avg.cpp#L110-L124), which is 80-bit on x86-64 Linux. The two can differ in the last bit: a sibling `SUM` in the select list, or turning the optimizer off, changes the answer.

On the 300 grouped pairs tried with a sum below 2^53 over 1,025 to 19,999 rows where the readings differ, the native path returned the 80-bit value in all 300; the ungrouped query returned the other one.

Reproduction:

- On x86-64 Linux, `CREATE TABLE t AS SELECT 4299183::BIGINT v FROM range(88084) UNION ALL SELECT 4315898::BIGINT;` then compare `SELECT avg(v) FROM t` with `SELECT g, avg(v) FROM (SELECT 0 g, v FROM t) GROUP BY g`; engines/duckdb/probes/avg_int_shapes.py runs 300 such pairs per shape. Sum 378693551270 over 88085 rows is one pair that separates them. Run as written on x86-64 Linux (homelab, 2.0.0): the ungrouped mean is `0x1.0666bcc2506abp+22`, the grouped one `0x1.0666bcc2506acp+22`.

How sverify handles it:

- The fact duckdb-avg-int states the set of values the mean can take over every shape; the profile follows it (12d-2). Nothing is written around it.

Status: Reproduces on 2.0.0 (Python wheel) on x86-64 Linux; arm64 macOS gives the same value for both queries, where `long double` is a double. Not checked against the latest release or main, and the duckdb/duckdb issues were not searched.

See: facts [duckdb-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-avg-int); issues [\#1608](https://github.com/AlexanderNenninger/sverify/issues/1608); files [`engines/duckdb/probes/avg_int_shapes.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/probes/avg_int_shapes.py).

Found by worker 8 (#1608 item 12, 12d), ruling 74; engines/duckdb/probes/avg_int_shapes.py.

- Checked 2026-11-18 against duckdb 2.0.0: probe on x86-64 Linux (homelab) and arm64 macOS; the source read at v2.0.0; the repro's table run as written on x86-64 Linux


## DD-12: `iceberg_scan` on the metadata of an Iceberg table that was overwritten with no rows raises \`Invalid Input …


<span class="lg-dot lg-dot-closed">duplicate</span> DuckDB 2.0.1 bug


`iceberg_scan` on the metadata of an Iceberg table that was overwritten with no rows raises `Invalid Input Error: Invalid Avro file block count or size`. The table's snapshot has a manifest list with no entries, which is valid Avro (fastavro reads it as an empty list) and which pyiceberg scans as 0 rows. DuckDB's reader takes the file with no data blocks as corrupt.

A table emptied by a delete that leaves a position-delete file reads as an empty result; the failure needs a snapshot with no manifests at all.

Reproduction:

- `t = catalog.create_table('db.t', schema=pa.schema([('id', pa.int64())])); t.append(pa.table({'id': [1]})); t.overwrite(pa.table({'id': pa.array([], pa.int64())}))`, then `INSTALL iceberg; LOAD iceberg; SELECT * FROM iceberg_scan('<t.metadata_location>')` (pyiceberg 0.10 with a SQLite catalog, DuckDB 2.0.1): the error. The same call before the overwrite returns `(1,)`.

How sverify handles it:

- None in sverify: it reads Iceberg with pyiceberg. The test of the quarantine table's readers (`python/tests/test_io_sink_readers.py`) reads an emptied quarantine table with pyiceberg only and says why.

Status: Covered by [duckdb/duckdb-avro#148](https://github.com/duckdb/duckdb-avro/issues/148) (open, no fix yet): DuckDB 2.0 rejects the empty manifest list pyiceberg writes. Reproduces on 2.0.1 and the 2.0.2 nightly with pyiceberg 0.12.0; the overwrite case is worth a comment there.

See: upstream <https://github.com/duckdb/duckdb-avro/issues/148>; files [`python/tests/test_io_sink_readers.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_sink_readers.py).

Found by \#2423: DuckDB's iceberg_scan as an outside reader of the quarantine table.

- Checked 2026-11-22 against duckdb 2.0.1: repro run on the pinned release, with fastavro reading the manifest list; the extension's main not checked
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, pyiceberg 0.12.0: Reproduces on 2.0.1 and the 2.0.2 nightly with pyiceberg 0.12.0. Covered by duckdb/duckdb-avro#148 (open, filed 2026-10-27): the same empty manifest list rejected by 2.0; the earlier searches missed duckdb-avro.


## DD-13: `QUANTILE_CONT` and `MEDIAN` of a `DECIMAL(18,0)` interpolate through `double`, so where the inputs are …


<span class="lg-dot lg-dot-open">confirmed</span> DuckDB 2.0.0-2.0.1 bug


`QUANTILE_CONT` and `MEDIAN` of a `DECIMAL(18,0)` interpolate through `double`, so where the inputs are past 2^53 the result is a value neither input brackets: the median of 900719925474099301 and 900719925474099303 is 900719925474099328, also at q = 0.3.

A DECIMAL result is also truncated where DuckDB's casts round half away from zero: `median(1.5, 1.6)` as `DECIMAL(2,1)` is 1.5.

Reproduction:

- ``` sql
  SELECT quantile_cont(x, 0.5), quantile_cont(x, 0.3)
  FROM (VALUES (900719925474099301::DECIMAL(18,0)), (900719925474099303::DECIMAL(18,0))) t(x);
  -- 900719925474099328, 900719925474099328
  SELECT median(x) FROM (VALUES (1.5::DECIMAL(2,1)), (1.6::DECIMAL(2,1))) t(x);
  -- 1.5 (1.55 rounds half away to 1.6)
  ```

How sverify handles it:

- The engine fact records the interpolation; sverify models DuckDB's `quantile_cont` from it.

Status: Reproduces on DuckDB 2.0.1, the latest release, and on the 2.0.2 and 2.1.0 nightlies. duckdb#24314 (closed) fixed the DECIMAL(38,0) case. The open PR [duckdb#24883](https://github.com/duckdb/duckdb/pull/24883) gives integer and DECIMAL widths exact interpolation, which would fix the first case; it and \#29343 treat truncation of the second case as intended. Report the first case, citing \#24883, or comment there.

See: facts [duckdb-quantile-cont-interpolation](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-quantile-cont-interpolation); upstream <https://github.com/duckdb/duckdb/issues/24314>, <https://github.com/duckdb/duckdb/pull/24883>.

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-quantile-cont-interpolation (probe of 2026-11-20).

- Checked 2026-11-29 against duckdb 2.0.1: both queries on 2.0.1 and 2.0.0; duckdb/duckdb searched
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, duckdb main 06afe9150a: Reproduces on 2.0.1 and both nightlies. Open PR duckdb#24883 is not temporal-only: it gives every integer and DECIMAL width exact interpolation, so it would fix the first case. It and open PR \#29343 describe DECIMAL interpolation as flooring or truncating, so the second case looks intended upstream.


## DD-14: The text functions page says `contains` does not support collations


<span class="lg-dot lg-dot-open">confirmed</span> DuckDB 2.0.0-2.0.1 bug


The text functions page says `contains` does not support collations. `contains` pushes combinable collations into its arguments, so a `VARCHAR COLLATE NOCASE` argument matches ignoring case, and DuckDB's own tests pin that.

Reproduction:

- ``` sql
  SELECT contains('ABC' COLLATE NOCASE, 'b'), contains('ABC', 'b');
  -- true, false
  ```

How sverify handles it:

- The engine fact follows the engine and notes the docs are out of date.

Status: The documentation, not the engine. Reproduces on DuckDB 2.0.1, the latest release. No upstream issue found.

See: facts [duckdb-string-match-case](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-string-match-case).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-string-match-case.

- Checked 2026-11-29 against duckdb 2.0.1: the query above on 2.0.1 and 2.0.0; duckdb/duckdb searched
- Checked 2026-11-30 against duckdb 2.0.1, duckdb-web main 940c8fb5: Reproduces on 2.0.1 and both nightlies; `text.md` line 42 on duckdb-web main still says `contains` supports no collations. duckdb#29531 (merged 2026-11-28) makes the same note wrong for `suffix`/`ends_with` once released. No issue found.


## DD-15: Every narrowing timestamp cast (`TIMESTAMP_NS` to `TIMESTAMP` or `TIMESTAMP_MS`, `TIMESTAMP` to …


<span class="lg-dot lg-dot-closed">not a bug</span> DuckDB 2.0.0-2.0.1 bug


Every narrowing timestamp cast (`TIMESTAMP_NS` to `TIMESTAMP` or `TIMESTAMP_MS`, `TIMESTAMP` to `TIMESTAMP_MS` or `TIMESTAMP_S`, `TIMESTAMP_MS` to `TIMESTAMP_S`) rounds to the nearest unit, ties away from 1970-01-01: 00:00:00.5 becomes 00:00:01 and 1969-12-31 23:59:59.5 becomes 23:59:59. [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) floors. It is an engine fact, not a defect.

Reproduction:

- ``` sql
  SELECT CAST(x AS TIMESTAMP_S)::VARCHAR, date_trunc('second', x)::VARCHAR
  FROM (VALUES (TIMESTAMP '1970-01-01 00:00:00.5'), (TIMESTAMP '1970-01-01 00:00:00.4'), (TIMESTAMP '1969-12-31 23:59:59.6')) v(x);
  -- 1970-01-01 00:00:01 | 1970-01-01 00:00:00
  -- 1970-01-01 00:00:00 | 1970-01-01 00:00:00
  -- 1970-01-01 00:00:00 | 1969-12-31 23:59:59
  ```

How sverify handles it:

- The SQL lift refuses a cast to `TIMESTAMP_S` or `TIMESTAMP_MS` (`sql_lift/casts.py`) and names [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc), the reference's floor (D61).

Status: Intended: DuckDB's narrowing casts round to the nearest unit, ties away from the epoch (`Timestamp::GetEpochRounded`, "Round away from the epoch"; its test `test_timestamp_round_to_lower_precision_overflow`). The first reading, truncation toward zero for `TIMESTAMP_NS` and a floor for `TIMESTAMP_S`, came from probes whose values cannot tell rounding apart from either. Checked on DuckDB 2.0.1.

See: facts [duckdb-ts-narrow-rounds](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-ts-narrow-rounds); files [`python/src/sverify/sql_lift/casts.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/casts.py), [`engines/duckdb/facts/duckdb-ts-narrow-rounds.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ts-narrow-rounds.json).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-ts-narrow-toward-zero.

- Checked 2026-11-29 against duckdb 2.0.1: the repro on 2.0.1 and 2.0.0
- Checked 2026-11-29 against duckdb 2.0.1: the rounding probes in the fact's 2026-11-29 provenance; https://github.com/duckdb/duckdb/blob/v2.0.1/src/common/types/timestamp.cpp#L536-L548


## DD-16: `'2024-01-01 '::DATE` and `'2024-01-01 10:00:00 '::TIMESTAMP` accept a trailing space; \`'2024-01-01 …


<span class="lg-dot lg-dot-open">confirmed</span> DuckDB 2.0.1 bug


`'2024-01-01 '::DATE` and `'2024-01-01 10:00:00 '::TIMESTAMP` accept a trailing space; `'2024-01-01 '::TIMESTAMP` raises `invalid timestamp field format`.

Reproduction:

- ``` sql
  SELECT '2024-01-01 '::DATE;            -- 2024-01-01
  SELECT '2024-01-01 10:00:00 '::TIMESTAMP;  -- 2024-01-01 10:00:00
  SELECT '2024-01-01 '::TIMESTAMP;       -- Conversion Error: invalid timestamp field format
  ```

How sverify handles it:

- The SQL lift (`sql_lift/temporal.py`) reads a timestamp literal as DuckDB does, refusing the date-only form with trailing space.

Status: Reproduces on DuckDB 2.0.1, the latest release. Minor. No upstream issue found.

See: files [`python/src/sverify/sql_lift/temporal.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/temporal.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in python/src/sverify/sql_lift/temporal.py.

- Checked 2026-11-29 against duckdb 2.0.1: the three casts above
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, duckdb main 06afe9150a: Reproduces on 2.0.1 and both nightlies. No duplicate; related only: \#28587, \#28703, \#28451.


## DD-17: On 2.0.0 a struct cast that pairs fields by name, where the positional pairing would not fail but the …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


On 2.0.0 a struct cast that pairs fields by name, where the positional pairing would not fail but the named one does, raised `INTERNAL Error: Scalar function "__cast" threw an execution error, but the function is not marked as fallible`, and the database was invalidated. The cast's fallibility analysis paired the fields by position (2.0.1's test `cast/struct_cast_can_throw.test`). 2.0.1 raises a Conversion Error.

Reproduction:

- ``` sql
  CREATE TABLE t AS SELECT {'a': 100000, 'b': 1::SMALLINT} AS s;
  SELECT CAST(s AS STRUCT(b INTEGER, a SMALLINT)) FROM t;
  -- 2.0.0: INTERNAL Error …, then every query: FATAL Error: database has been invalidated
  -- 2.0.1: Conversion Error: Type INT32 with value 100000 can't be cast … INT16
  ```

How sverify handles it:

- Nothing to work around on 2.0.1; the engine fact records both versions.

Status: Reproduces on DuckDB 2.0.0; fixed in 2.0.1, the release uv.lock pins.

See: facts [duckdb-struct-cast-by-name](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-struct-cast-by-name).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-struct-cast-by-name.

- Checked 2026-11-29 against duckdb 2.0.0: the repro raises or gives the old value
- Checked 2026-11-29 against duckdb 2.0.1: the repro gives the fixed value


## DD-18: On 2.0.0 `(-9223372036854775808)::BIGINT % -1` raised `Out of Range Error: Overflow in division`; the …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


On 2.0.0 `(-9223372036854775808)::BIGINT % -1` raised `Out of Range Error: Overflow in division`; the remainder is 0 (PostgreSQL gives 0). 2.0.1 gives 0.

Reproduction:

- ``` sql
  SELECT (-9223372036854775808)::BIGINT % -1;
  -- 2.0.0: Out of Range Error: Overflow in division of -9223372036854775808 / -1
  -- 2.0.1: 0
  ```

How sverify handles it:

- Nothing to work around on 2.0.1; the engine fact records both versions.

Status: Reproduces on DuckDB 2.0.0; fixed in 2.0.1, the release uv.lock pins.

See: facts [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-R15-int-modulus); files [`python/src/sverify/sql_lift/core.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/core.py).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-R15-int-modulus.

- Checked 2026-11-29 against duckdb 2.0.0: the repro raises or gives the old value
- Checked 2026-11-29 against duckdb 2.0.1: the repro gives the fixed value


## DD-19: On 2.0.0 `fsum`, `favg`, `kahan_sum` and `sumkahan` of one infinity plus finite values gave NaN; the sum …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


On 2.0.0 `fsum`, `favg`, `kahan_sum` and `sumkahan` of one infinity plus finite values gave NaN; the sum is the infinity. 2.0.1 gives the infinity.

Reproduction:

- ``` sql
  SELECT fsum(x), kahan_sum(x), favg(x) FROM (VALUES ('inf'::DOUBLE), (1.0)) t(x);
  -- 2.0.0: nan, nan, nan
  -- 2.0.1: inf, inf, inf
  ```

How sverify handles it:

- Nothing to work around on 2.0.1; the engine fact records both versions.

Status: Reproduces on DuckDB 2.0.0; fixed in 2.0.1, the release uv.lock pins.

See: facts [duckdb-fsum-infinity](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-fsum-infinity).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-fsum-infinity.

- Checked 2026-11-29 against duckdb 2.0.0: the repro raises or gives the old value
- Checked 2026-11-29 against duckdb 2.0.1: the repro gives the fixed value


## DD-20: On 2.0.0 `yearweek`, `week` and `isoyear` raised `Conversion Error: Date out of range: -5877641-1-1` on …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


On 2.0.0 `yearweek`, `week` and `isoyear` raised `Conversion Error: Date out of range: -5877641-1-1` on valid dates before 5877641-01-04 BC, whose ISO year starts before DuckDB's first date; `year` and `dayofweek` did not. 2.0.1 returns values.

Reproduction:

- ``` sql
  SELECT yearweek('5877641-01-01 (BC)'::DATE), week('5877641-01-01 (BC)'::DATE), isoyear('5877641-01-01 (BC)'::DATE);
  -- 2.0.0: Conversion Error: Date out of range: -5877641-1-1
  -- 2.0.1: -587764153, 53, -5877641
  ```

How sverify handles it:

- Nothing to work around on 2.0.1; the engine fact records both versions.

Status: Reproduces on DuckDB 2.0.0; fixed in 2.0.1, the release uv.lock pins.

See: facts [duckdb-yearweek](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-yearweek); files [`python/src/sverify/black_box.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/black_box.py).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-yearweek.

- Checked 2026-11-29 against duckdb 2.0.0: the repro raises or gives the old value
- Checked 2026-11-29 against duckdb 2.0.1: the repro gives the fixed value


## DD-21: On 2.0.0 `TRY_CAST` of a JSON value to a `MAP` whose key does not convert raised \`Conversion Error: Failed …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


On 2.0.0 `TRY_CAST` of a JSON value to a `MAP` whose key does not convert raised `Conversion Error: Failed to cast value to numerical … Cannot default to NULL, because map keys cannot be NULL`; the cast page says `TRY_CAST` gives NULL on failure. 2.0.1 gives NULL.

Reproduction:

- ``` sql
  SELECT TRY_CAST('{"x":1}'::JSON AS MAP(INTEGER, INTEGER));
  -- 2.0.0: Conversion Error … map keys cannot be NULL
  -- 2.0.1: NULL
  ```

How sverify handles it:

- Nothing to work around on 2.0.1. The engine fact read this from source; the repro confirms it.

Status: Reproduces on DuckDB 2.0.0; fixed in 2.0.1, the release uv.lock pins.

See: facts [duckdb-exec-try](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-try).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-exec-try.

- Checked 2026-11-29 against duckdb 2.0.0: the repro raises or gives the old value
- Checked 2026-11-29 against duckdb 2.0.1: the repro gives the fixed value


## DD-22: With a named `unity_catalog` secret, `ATTACH … (TYPE unity_catalog)` does not fail on the missing default …


<span class="lg-dot lg-dot-closed">duplicate</span> DuckDB 2.0.0 bug


With a named `unity_catalog` secret, `ATTACH … (TYPE unity_catalog)` does not fail on the missing default secret: it sends requests to an empty endpoint (`/api/2.1/…` with no host) and fails with "Could not resolve hostname".

Reproduction:

- ``` sql
  INSTALL unity_catalog; LOAD unity_catalog;
  CREATE SECRET uc (TYPE unity_catalog, TOKEN 'x', ENDPOINT 'http://127.0.0.1:8080');
  ATTACH 'unity' AS unity (TYPE unity_catalog);
  -- IO Error: … Could not resolve hostname (an empty endpoint)
  ```

How sverify handles it:

- sverify's Unity Catalog reads use an unnamed secret (the engine fact).

Status: Seen on DuckDB 2.0.0 with the unity_catalog extension against a local Unity Catalog server; not run in this sweep, which had no catalog server. duckdb/unity_catalog#48 (open, on 1.3.0) reports that a named secret is not supported.

See: facts [duckdb-IO1](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-IO1); upstream <https://github.com/duckdb/unity_catalog/issues/48>.

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-IO1.

- Checked 2026-11-29 against duckdb 2.0.0: from the fact's probe; not rerun here (no catalog server)
- Checked 2026-11-30 against duckdb 2.0.1, unity_catalog main read: Reproduces on 2.0.1: ATTACH without `SECRET` succeeds, then `SHOW ALL TABLES` and DETACH fail on an HTTP GET with no host; `SECRET <name>` works around it. duckdb/unity_catalog#48 is open with no comments, so the comment is still worth posting.


## DD-23: The unity_catalog extension ignores the `endpoint_url` the catalog vends with temporary credentials: its …


<span class="lg-dot lg-dot-closed">unverified</span> DuckDB 2.0.0 bug


The unity_catalog extension ignores the `endpoint_url` the catalog vends with temporary credentials: its internal secret `__internal_uc_<id>` sends reads to AWS, which fail with `InvalidAccessKeyId` on MinIO or another S3-compatible store.

Reproduction:

- Attach a Unity Catalog whose tables live on MinIO and read one: `InvalidAccessKeyId` from AWS. Setting the global `s3_endpoint`, `s3_url_style` and `s3_use_ssl` makes it work.

How sverify handles it:

- sverify sets the global S3 settings (the engine fact).

Status: Seen on DuckDB 2.0.0 with the unity_catalog extension and MinIO; not run in this sweep, which had no catalog server. duckdb/unity_catalog#116 (open) is about vending on non-AWS clouds, not the endpoint.

See: facts [duckdb-IO2](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-IO2).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-IO2.

- Checked 2026-11-29 against duckdb 2.0.0: from the fact's probe; not rerun here (no catalog server)


## DD-24: The optimizer pushes a `WHERE` conjunct that references one side of an inner join (or of a left join the …


<span class="lg-dot lg-dot-open">filed</span> DuckDB 2.0.0-2.0.1 bug


The optimizer pushes a `WHERE` conjunct that references one side of an inner join (or of a left join the filter makes inner) into that side's scan, with no `CanThrow` test. When the other input is empty the join has no rows, yet the pushed filter still runs on every row of its side and raises: `10 // a.x` raises `Division by zero` and `a.s::INTEGER` a conversion error. With a non-empty other input the dynamic join filter removes the unmatched rows in the scan first, and nothing raises.

Reproduction:

- ``` sql
  CREATE TABLE a AS SELECT * FROM (VALUES (1, 0, 'x'), (2, 5, '7')) t(k, x, s);
  CREATE TABLE b (k INTEGER);
  SELECT * FROM a JOIN b ON a.k = b.k WHERE 10 // a.x > 1;       -- Division by zero
  SELECT * FROM a JOIN b ON a.k = b.k WHERE a.s::INTEGER > 1;    -- Conversion Error
  SELECT * FROM b LEFT JOIN a ON a.k = b.k WHERE 10 // a.x > 1;  -- Division by zero
  INSERT INTO b VALUES (2);
  SELECT * FROM a JOIN b ON a.k = b.k WHERE 10 // a.x > 1;       -- [(2, 5, '7', 2)]
  ```

How sverify handles it:

- The engine fact records it as open. The reference's issue analysis evaluates filters on `Rel.loose` (filters removed, inner joins widened to cross joins), which covers every row except where the other input is empty; that case is outside the reference's model.

Status: Filed as [duckdb#29616](https://github.com/duckdb/duckdb/issues/29616) on 2026-11-30. Reproduces on 2.0.1 and the 2.0.2 and 2.1.0 nightlies. Two optimizer passes each push the raising conjunct into the join input's scan: `filter_pushdown` and `join_order`; with both disabled the queries return no rows. DuckDB fixed the same pattern for aggregates (#28568, by \#28573).

See: facts [duckdb-exec-filter-pushdown](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-filter-pushdown); upstream <https://github.com/duckdb/duckdb/issues/29616>; files [`engines/duckdb/facts/duckdb-exec-filter-pushdown.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-exec-filter-pushdown.json), [`python/tools/sverify_dev/slt.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/slt.py).

Found by the upstream-bug sweep of 2026-11-29: engine fact duckdb-exec-filter-pushdown.

- Checked 2026-11-29 against duckdb 2.0.1: the repro above
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.0.2.dev2611230823, duckdb main 06afe9150a: Reproduces on 2.0.1 and both nightlies. No duplicate; the same class was fixed for aggregates (#28568, by \#28573). Not run on a build of main after the pushdown PRs \#29578 and \#29520.
- Checked 2026-11-30 against duckdb 2.0.1, duckdb nightly 2.1.0.dev2611161157, duckdb main 06afe9150a: Report drafted and filed (duckdb#29616); `repros/DD-24.py` run on 2.0.1, 2.0.2.dev2611230823 and 2.1.0.dev2611161157: both `filter_pushdown` and `join_order` push the filter; main's pushdown code read, no `CanThrow` check for joins.


## DD-25: On 2.0.0, `CAST(x AS DOUBLE)` of a `DECIMAL` of 19 digits or more can differ from the nearest double: the …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0 bug fixed in 2.0.1


On 2.0.0, `CAST(x AS DOUBLE)` of a `DECIMAL` of 19 digits or more can differ from the nearest double: the cast rounds twice. 2.0.1 gave the nearest double in every probed case.

Reproduction:

- ``` sql
  SELECT CAST(CAST('-9827240912520305664' AS DECIMAL(19, 0)) AS DOUBLE);
  -- 2.0.0: -9.827240912520305e18
  -- the nearest double, which 2.0.1 gives: -9.827240912520307e18
  ```

How sverify handles it:

- The writer casts a decimal to a double through its text, `CAST(CAST(x AS VARCHAR) AS DOUBLE)` ([Dialect.decimal_to_float](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_to_float)), which gives the nearest double at both versions.

Status: Reproduces on DuckDB 2.0.0; not seen on 2.0.1, the release uv.lock pins. sverify supports 2.0.0 too.

See: facts [duckdb-decimal-to-double](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-decimal-to-double); issues [\#2824](https://github.com/AlexanderNenninger/sverify/issues/2824); files [`engines/duckdb/facts/duckdb-decimal-to-double.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-to-double.json), [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/tests/test_duckdb_renderings.py), [`python/src/sverify/sql/core/_base.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql/core/_base.py).

Found by \#2824's named renderings: a probe of the native cast on 2.0.0 and 2.0.1 (engine fact duckdb-decimal-to-double).

- Checked 2026-12-05 against duckdb 2.0.0: 583 of 143,550 values over every DECIMAL(p, s) differ from the nearest double
- Checked 2026-12-05 against duckdb 2.0.1: none of the same values differ


## DD-26: `FilterPushdown::PushdownSetOperation` (`src/optimizer/pushdown/pushdown_set_operation.cpp`) copies a …


<span class="lg-dot lg-dot-open">confirmed</span> DuckDB 2.0.1 bug


`FilterPushdown::PushdownSetOperation` (`src/optimizer/pushdown/pushdown_set_operation.cpp`) copies a filter over a set operation into each of its inputs, with no `CanThrow` test. For `INTERSECT` and `EXCEPT` a value found only in the second input is never in the result, yet the filter raises on it: `10 // x` a division by zero, `-x` an overflow. Unlike DD-24, neither input has to be empty.

Reproduction:

- ``` sql
  CREATE TABLE t AS SELECT 5::BIGINT AS i;
  CREATE TABLE u AS SELECT unnest([0, 5])::BIGINT AS k;
  SELECT x FROM (SELECT i AS x FROM t INTERSECT SELECT k AS x FROM u) q WHERE 10 // x > 1;
  -- Division by zero; with SET disabled_optimizers = 'filter_pushdown': 5
  DELETE FROM u WHERE k = 5;
  SELECT x FROM (SELECT i AS x FROM t EXCEPT SELECT k AS x FROM u) q WHERE 10 // x > 1;
  -- Division by zero; with SET disabled_optimizers = 'filter_pushdown': 5
  ```

How sverify handles it:

- The SQL sverify writes has an `EXISTS` in place of the set operation, and gives the right rows. The user's own SQL, run on DuckDB directly, can raise although [verify](../reference/verify.md#sverify.verify) names no such risk for the second input. The nightly fuzz runs that SQL, and its rule in `fuzz_explained.json` names this record.

Status: Reproduces on 2.0.1. Not run on a nightly or on main. Two searches of DuckDB's issues found no duplicate; the join passes have the same gap (DD-24).

See: facts [duckdb-exec-filter-pushdown](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-filter-pushdown); issues [\#5206](https://github.com/AlexanderNenninger/sverify/issues/5206); files [`engines/duckdb/facts/duckdb-exec-filter-pushdown.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-exec-filter-pushdown.json), [`python/tools/sverify_dev/fuzz_explained.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/fuzz_explained.json).

Found by the nightly fuzz (#747), signatures 8b333411d3cb and e840bd8af3f3.

- Checked 2026-12-23 against duckdb 2.0.1: the repro above; `INTERSECT ALL` and `EXCEPT ALL` raise too. With `filter_pushdown` disabled all four give 5.


## DD-27: A `LIMIT n` without an `ORDER BY` or `OFFSET` over a `LEFT`, `RIGHT`, `FULL`, lateral or `ASOF LEFT` join …


<span class="lg-dot lg-dot-settled">fixed upstream</span> DuckDB 2.0.0-2.0.1 bug fixed in 2.1.0 (unreleased)


A `LIMIT n` without an `ORDER BY` or `OFFSET` over a `LEFT`, `RIGHT`, `FULL`, lateral or `ASOF LEFT` join (that one with the condition in its `ON`) returns every row where a condition on the join's optional side lies outside that column's stored minimum and maximum. The optimized plan has an `EMPTY_RESULT` for that side and no limit. With the `statistics_propagation` optimizer off, or `join_order` off, the limit is there. The limit is also lost with a `GROUP BY` or a window between it and the join, and when a view holds the join. `SEMI` and `ANTI` joins, `UNION ALL` and `LIMIT … OFFSET 0` keep it.

Reproduction:

- ``` sql
  CREATE TABLE a AS SELECT i AS k FROM range(5) r(i);
  CREATE TABLE b AS SELECT i AS k, i AS w FROM range(5) r(i);
  SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.w < 0 LIMIT 2;              -- 5 rows
  SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.w < 0 ORDER BY a.k LIMIT 2;  -- 2 rows
  ```

How sverify handles it:

- DuckDB's writer puts `OFFSET 0` after every `LIMIT` without an `ORDER BY` (`DuckDBDialect.bare_limit`), whatever it reads, since a table it reads may be a view with such a join. The guard can go once the oldest DuckDB sverify supports is 2.1.0, where the nightly keeps the limit; `test_duckdb_still_loses_a_bare_limit` fails on the first DuckDB that no longer needs it.

Status: Reproduces on DuckDB 2.0.0 and 2.0.1 and not on 1.4.4 or the 2.1.0 nightly 2.1.0.dev2612211253. The 2.0.2 nightly 2.0.2.dev2612181210 still has it. The fix's pull request wasn't looked up, and three searches of DuckDB's issues found no report.

See: issues [\#5352](https://github.com/AlexanderNenninger/sverify/issues/5352); files [`engines/duckdb/src/sverify_duckdb/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py), [`engines/duckdb/tests/test_duckdb_bare_limit.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/tests/test_duckdb_bare_limit.py).

Found by a search with randomly composed SQL on the 0.12.0 release (#5341).

- Checked 2026-12-23 against duckdb 2.0.1: Also 2.0.0 (reproduces), 1.4.4 and 2.1.0.dev2612211253 (2 rows).


## DD-28: From `t.i = u.k AND t.i + t.i = 2` the optimizer makes `u.k + u.k = 2` and evaluates it in `u`'s scan


<span class="lg-dot lg-dot-open">confirmed</span> DuckDB 2.0.1 bug


From `t.i = u.k AND t.i + t.i = 2` the optimizer makes `u.k + u.k = 2` and evaluates it in `u`'s scan. It raises there on a row that no row of `t` meets: an overflow, a division by zero, a failed cast. An inner and a left join do it, and a correlated `EXISTS` and `NOT EXISTS`, for a comparison of the expression with a constant, also where the constant comes through a second equality (`u.v = t.i + t.i AND u.v = 2`). Unlike DD-24, neither input has to be empty.

Reproduction:

- ``` sql
  CREATE TABLE t AS SELECT unnest([1, 2])::BIGINT AS i;
  CREATE TABLE u AS SELECT unnest([1, 9223372036854775807])::BIGINT AS k;
  SELECT t.i FROM t JOIN u ON t.i = u.k AND t.i + t.i = 2;
  -- Overflow in addition of INT64 (9223372036854775807 + 9223372036854775807)!
  -- with SET disabled_optimizers = 'filter_pullup' (or 'filter_pushdown'): 1
  ```

How sverify handles it:

- On DuckDB sverify writes a term of a join's condition, or of an `EXISTS`'s, that can raise as `CASE WHEN c THEN TRUE ELSE FALSE END`, which DuckDB doesn't copy (`DuckDBDialect.join_term`). One key at least and the orders between the sides stay as they are, so the join is still hashed. The user's own SQL, run on DuckDB directly, can raise although [verify](../reference/verify.md#sverify.verify) proves the query.

Status: Reproduces on 2.0.1. Not run on a nightly or on main. Two searches of DuckDB's issues found no duplicate.

See: facts [duckdb-exec-filter-pushdown](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-exec-filter-pushdown); issues [\#5464](https://github.com/AlexanderNenninger/sverify/issues/5464); files [`engines/duckdb/src/sverify_duckdb/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py), [`engines/duckdb/facts/duckdb-exec-filter-pushdown.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-exec-filter-pushdown.json), [`python/tests/test_correlated_exists.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_correlated_exists.py).

Found by a probe for \#5151.

- Checked 2026-12-24 against duckdb 2.0.1: the repro above, with each of the two optimizers disabled too.


## DD-29: `list_position` returns an INTEGER and casts the position it found without a check …


<span class="lg-dot lg-dot-open">confirmed</span> DuckDB 2.0.1 bug


`list_position` returns an INTEGER and casts the position it found without a check (`UnsafeNumericCast<int32_t>` in `ListSearchSimpleOp`). In a list of more than 2147483647 elements a later position comes out negative, without an error. `len` of the list is right.

Reproduction:

- ``` python
  # engines/duckdb/probes/list_position_32_bits.py, about 2.5 GB:
  # one list of 2147483656 booleans, only the last one true
  con.sql("SELECT len(l), list_position(l, true) FROM t")
  # 2147483656, -2147483640
  ```

How sverify handles it:

- On DuckDB sverify writes `list_position`, and the order of two lists, which uses it, with a check that raises where a list is longer than 2147483647 elements (`DuckDBDialect.past_positions`). The user's own SQL, run on DuckDB directly, gives the negative number.

Status: Reproduces on 2.0.1. Not run on a nightly or on main, and DuckDB's issues weren't searched.

See: facts [duckdb-list-position-32-bits](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-list-position-32-bits); issues [\#6245](https://github.com/AlexanderNenninger/sverify/issues/6245); files [`engines/duckdb/src/sverify_duckdb/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py), [`engines/duckdb/facts/duckdb-list-position-32-bits.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-list-position-32-bits.json), [`engines/duckdb/tests/test_duckdb_renderings.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/tests/test_duckdb_renderings.py).

Found by a source reading for \#5484.

- Checked 2026-12-27 against duckdb 2.0.1: engines/duckdb/probes/list_position_32_bits.py


# Great Docs


## GD-1: With `versions:` in `great-docs.yml`, `great-docs build` renders each version from a copy of the current tree


<span class="lg-dot lg-dot-closed">duplicate</span> Great Docs 0.17.0 bug


With `versions:` in `great-docs.yml`, `great-docs build` renders each version from a copy of the current tree. Only the API reference can come from the version's tag (`api_snapshot`, `git_ref`); the user guide, the README landing page and the site's configuration are those of the working tree. So an older version's folder shows today's guides beside that version's API, and each build renders every version again.

The version selector reads `<meta name="gd-version-map">`, which the build writes into each page before rendering, with an empty `pages` map. `buildVersionUrl` then opens the other version's home page even where that version has the page the reader is on.

Reproduction:

- ``` yaml
  # great-docs.yml of a project tagged v0.1.0, whose README changed since
  versions:
    - {tag: "0.2", label: "0.2.0", latest: true}
    - {tag: "0.1", label: "0.1.0", git_ref: v0.1.0}
  ```

  ``` bash
  great-docs build
  grep -c 'today' great-docs/_site/v/0.1/index.html  # the README of HEAD, not of v0.1.0
  grep -o 'gd-version-map" content="[^"]*' great-docs/_site/index.html | grep -o 'pages":{}'
  ```

How sverify handles it:

- `python/scripts/ci/docs_versions.py` builds each version with Great Docs from a `git worktree` of its own tag, keeps the built versions on the `docs-versions` branch, puts them together, and writes the full page map into every page's `gd-version-map`. The script can go once Great Docs builds each version from its tag.

Status: posit-dev/great-docs#774 (open) reports the result: the site of a release shows pages of the unreleased version, and a maintainer answered on it that it is not fixed yet. The cause below is read from 0.17.0's source (`_versioned_build.py`); the notes of 0.18.0, the latest release, change versioned builds' scoping and freeze caches, not where a version's pages come from.

See: upstream <https://github.com/posit-dev/great-docs/issues/774>; files [`python/scripts/ci/docs_versions.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/scripts/ci/docs_versions.py), [`.github/workflows/docs.yml`](https://github.com/AlexanderNenninger/sverify/blob/main/.github/workflows/docs.yml).

Found by \#2605, the docs site's version selector: reading 0.17.0's `_versioned_build.py` and `version-selector.js`.

- Checked 2026-12-11 against great-docs 0.17.0: from the source of `_versioned_build.py`, `core.py` (`_inject_version_selector`) and `assets/version-selector.js`; the 0.18.0 release notes


# Ibis


## IB-1: Ibis reads the deprecated `pd.options.future.infer_string` in `PandasType.from_ibis` …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


Ibis reads the deprecated `pd.options.future.infer_string` in `PandasType.from_ibis` (`ibis/formats/pandas.py:60`), so every `execute()` warns `Pandas4Warning: The 'future.infer_string' option is deprecated` under pandas 3.1, also for a scalar with no string in it.

Reproduction:

- `python -W error::DeprecationWarning -c "import ibis; ibis.literal(1).execute()"` raises `Pandas4Warning`.

How sverify handles it:

- The checks on data fetch their counts through Arrow (`_count` in `conditions.py`: `to_pyarrow().as_py()`), so users see no warning ([\#479](https://github.com/AlexanderNenninger/sverify/issues/479)). The tests still ignore the message (`filterwarnings` in `python/pyproject.toml`).

Status: Covered by [ibis-project/ibis#12219](https://github.com/ibis-project/ibis/issues/12219) (open, filed 2026-11-14), with fix PR [\#12220](https://github.com/ibis-project/ibis/pull/12220) (open). Reproduces on Ibis 12.0.0 and main with pandas 3.1.2; a comment could add that every user `execute()` warns.

See: issues [\#479](https://github.com/AlexanderNenninger/sverify/issues/479); upstream <https://github.com/ibis-project/ibis/issues/12219>, <https://github.com/ibis-project/ibis/pull/12220>; files [`python/src/sverify/conditions.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/conditions.py), [`python/pyproject.toml`](https://github.com/AlexanderNenninger/sverify/blob/main/python/pyproject.toml).

Found by \#479.

- Checked 2026-11-04 against ibis-framework 12.0.0, pandas 3.1.0: confirmed in 429157a (#479)
- Checked 2026-11-04 against ibis-framework 12.0.0, ibis main main f73d329, pandas 3.1.1, duckdb 1.5.6: also pandas 3.1.0
- Checked 2026-11-07 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.0, pandas 3.1.1: triage: repro run on 12.0.0; main read; ibis-project/ibis searched
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, pandas 3.1.2: Reproduces on 12.0.0 and main with pandas 3.1.2. Covered by ibis-project/ibis#12219 (open, filed 2026-11-14) and its fix PR \#12220 (open).


## IB-2: Ibis's DuckDB SQL for `TimeTruncate` is `DATE_TRUNC('HOUR', t)` of a TIME, which DuckDB has no overload …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis's DuckDB SQL for `TimeTruncate` is `DATE_TRUNC('HOUR', t)` of a TIME, which DuckDB has no overload for, so `t.time().truncate("h")` fails to bind on DuckDB.

Reproduction:

- `ibis.to_sql(t.select(x=t.ts.time().truncate("h")), dialect="duckdb")` gives `DATE_TRUNC('HOUR', CAST("t0"."ts" AS TIME))`; DuckDB 2.0.0 raises `Binder Error: No function matches the given name and argument types 'date_trunc(STRING_LITERAL, TIME)'`.

How sverify handles it:

- sverify's DuckDB SQL truncates a time of day on 1970-01-01 and casts back to TIME (`DuckDBDialect.time_trunc`). The coverage case "time truncate" is compared with Lean and the other engines rather than with Ibis's DuckDB SQL (`NO_DUCKDB_SQL` in `coverage_cases/temporal.py`).

Status: Reproduces on 12.0.0 with DuckDB 2.0.0; on Ibis main (6d40f963) the DuckDB compiler still has no `visit_TimeTruncate`. No upstream issue found.

See: facts [duckdb-time-plus-interval](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-time-plus-interval); issues [\#507](https://github.com/AlexanderNenninger/sverify/issues/507); files [`engines/duckdb/src/sverify_duckdb/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py), [`python/tools/sverify_dev/coverage_cases/temporal.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/coverage_cases/temporal.py).

Found by \#507.

- Checked 2026-11-04 against ibis-framework 12.0.0, duckdb 2.0.0: confirmed while adding the coverage case (#507)
- Checked 2026-11-04 against ibis-framework 12.0.0, ibis main main f73d329, duckdb 2.0.0: also duckdb 1.5.6
- Checked 2026-11-07 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.0: triage: repro run on 12.0.0; main read; ibis-project/ibis searched
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main: `DATE_TRUNC` of a `TIME` fails to bind. No duplicate; open PR \#12206 does not touch it.


## IB-3: Ibis's DuckDB SQL for `argmin`/`argmax` is `FIRST(x ORDER BY key)`


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis's DuckDB SQL for `argmin`/`argmax` is `FIRST(x ORDER BY key)`. A NULL `x` at the extreme key is intended (since ibis#10227). In a group whose keys are all NULL, it returns the `x` of a NULL-key row, where Ibis's Postgres SQL filters `key IS NOT NULL` and returns NULL.

Reproduction:

- For `t = ibis.memtable({"x": [1, None], "k": [1, 2]})`, `t.x.argmax(t.k)` on the DuckDB backend gives NULL (`FIRST("x" ORDER BY "k" DESC)`), while DuckDB's `max_by(x, k)` and `arg_max(x, k)` give 1. For `x = [5]` and `k = [NULL]`, `argmin` gives 5 and `arg_min` NULL.

How sverify handles it:

- sverify's producer gives `argmin`/`argmax` DuckDB's `arg_min`/`arg_max` meaning, the rows where neither side is NULL (`aggregates.arg_min_max`, `duckdb-arg-min-nulls`). The coverage case "argmin, argmax" is compared with Lean and the other engines rather than with Ibis's DuckDB SQL (`NO_DUCKDB_SQL` in `coverage_cases/aggregation.py`), and the catalogue's `iot-downsample` differs from Ibis's DuckDB SQL on synthetic data with NULL readings.

Status: Reproduces on 12.0.0 and Ibis main (f73d329), for a group whose keys are all NULL: DuckDB's `FIRST(x ORDER BY k)` gives the `x` of a NULL-key row, Ibis's Postgres SQL gives NULL. A NULL `x` at the extreme key is Ibis's chosen meaning ([\#10227](https://github.com/ibis-project/ibis/pull/10227), [\#10193](https://github.com/ibis-project/ibis/issues/10193)), so only the all-NULL-key group goes in the report.

See: facts [duckdb-arg-min-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-arg-min-nulls); issues [\#53](https://github.com/AlexanderNenninger/sverify/issues/53); files [`python/src/sverify/ibis_substrait/aggregates.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/aggregates.py), [`python/tools/sverify_dev/coverage_cases/aggregation.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/coverage_cases/aggregation.py).

Found by \#53.

- Checked 2026-11-04 against ibis-framework 12.0.0, duckdb 2.0.0: found by the catalogue probe of iot-downsample (#53)
- Checked 2026-11-04 against ibis-framework 12.0.0, ibis main main f73d329, duckdb 2.0.0: also duckdb 1.5.6
- Checked 2026-11-07 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.0: triage: repro run on 12.0.0; ibis-project/ibis searched
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main for the group whose keys are all NULL. No duplicate beyond the cited \#10193 and \#10227.


## IB-4: `ibis.window(preceding=10, following=-1)` compiles to `ROWS BETWEEN 10 preceding AND -1 following`


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


`ibis.window(preceding=10, following=-1)` compiles to `ROWS BETWEEN 10 preceding AND -1 following`. The SQL standard and DuckDB take only non-negative offsets, so DuckDB refuses the query; the signed offset means `1 PRECEDING`.

Reproduction:

- For `t = ibis.table({'s': 'string', 'm': 'timestamp', 'v': 'int64'}, name='t')`, `ibis.to_sql(t.mutate(a=t.v.mean().over(ibis.window(group_by='s', order_by='m', preceding=10, following=-1))), dialect='duckdb')` writes `ROWS BETWEEN 10 preceding AND -1 following`, and DuckDB raises `Invalid Input Error: Window ROWS FOLLOWING expression cannot be negative`. `preceding=-2` writes `-2 preceding` likewise.

How sverify handles it:

- sverify's Ibis producer reads a negative constant offset as the same number of rows on the other side (`following=-1` is `1 PRECEDING`, `windows._bound`), so the catalogue's `fin-volume-spike` verifies and runs; its `native` status (Ibis's own DuckDB SQL) stays an error. D74 lists it as row 20 (ruling 467, amendment A); `preceding=(k, j)` runs on both sides.

Status: Reproduces on 12.0.0 with DuckDB 2.0.0 (DuckDB raises once the table has rows); `visit_WindowFunction` on Ibis main (6d40f963) still writes the signed offset. No upstream issue: [\#8694](https://github.com/ibis-project/ibis/issues/8694) (closed 2024) made Ibis keep the sign of a range bound, which is what writes `-1 following`.

See: upstream <https://github.com/ibis-project/ibis/issues/8694>; files [`python/src/sverify/ibis_substrait/windows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/windows.py), [`python/tests/test_windows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_windows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md).

Found by catalogue probe of fin-volume-spike.

- Checked 2026-11-05 against ibis-framework 12.0.0, duckdb 2.0.0: ibis.to_sql and DuckDB's error, from the catalogue probe
- Checked 2026-11-07 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.0: triage: repro run on 12.0.0; main read; ibis-project/ibis searched
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main; `preceding=-2` needs a following bound of at least -2 to compile. No duplicate; related: open PR \#12198 (RANGE bounds).


## IB-5: Ibis's DuckDB compiler writes integer floor division `a // b` as `CAST(FLOOR(a / b) AS BIGINT)`: DuckDB's …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


Ibis's DuckDB compiler writes integer floor division `a // b` as `CAST(FLOOR(a / b) AS BIGINT)`: DuckDB's `/` divides as doubles, so the result is rounded wherever an operand is at or past 2^53 in magnitude. `(10^18 + 1) // 3` gives 333333333333333312, where the floor is 333333333333333333, and with a small dividend `2^53 // (2^53 + 1)` gives 1, where the floor is 0 (the divisor rounds to 2^53). Below 2^53 on both sides the double quotient never rounds across an integer, and the results agree.

Reproduction:

- ``` python
  import duckdb, ibis, pyarrow as pa
  t = ibis.table({'a': 'int64', 'b': 'int64'}, name='t')
  con = duckdb.connect()
  con.register('t', pa.table({'a': [10**18 + 1, 2**53], 'b': [3, 2**53 + 1]}))
  ibis.duckdb.from_connection(con).to_pyarrow(t.select(r=t.a // t.b)).to_pylist()
  # [{'r': 333333333333333312}, {'r': 1}]: the floors are 333333333333333333 and 0
  ibis.to_sql(t.select(r=t.a // t.b), dialect='duckdb')   # CAST(FLOOR(a / b) AS BIGINT)
  ```

How sverify handles it:

- sverify's Ibis frontend keeps the reference's exact floor division (`int.div`), a listed exception of D74 (ruling 294): on an operand at or past 2^53 in magnitude its value is the exact floor, and Ibis on DuckDB's is the rounded one.

Status: Seen on 12.0.0, the release uv.lock pins, with DuckDB 2.0.1; not yet checked against the latest release or searched upstream.

See: files [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`python/tests/test_ibis_vs_duckdb.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_vs_duckdb.py).

Found by the Ibis frontend audit's check of D74's exceptions against Ibis on DuckDB (ruling 293, C1).

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above, and every pair of 2^53 - 1, 2^53, 2^53 + 1 (both signs) with small and with each other


## IB-6: Ibis types a decimal `+`, `-` and `*` as its operands' highest-precedence type …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


Ibis types a decimal `+`, `-` and `*` as its operands' highest-precedence type (`ibis.expr.rules.highest_precedence_dtype`): `d * d`, `d + d` and `1 - d` of a `decimal(15,2)` are `decimal(15,2)`. The DuckDB backend writes a plain `*`, `+` or `-`, DuckDB computes the result at its own wider type (`DECIMAL(18,4)` for the product, `DECIMAL(16,2)` for the sum), and `to_pyarrow` casts it to Ibis's type, which raises `ArrowInvalid` wherever the exact result needs more decimal places (`Rescaling Decimal value would cause data loss`: `12.34 * 12.34` is 152.2756) or more digits (`Decimal value does not fit in precision 15`: `d + d` at 9999999999999.99). Where the result fits Ibis's type the value is exact (`2.00 * 3.00` is 6.00). Two decimal operands of different types do not build: `decimal(10,4) * decimal(15,2)` raises `IbisTypeError: Cannot compute precedence`.

Reproduction:

- ``` python
  import duckdb, ibis, pyarrow as pa
  from decimal import Decimal as D
  t = ibis.table({'d': 'decimal(15,2)'}, name='t')
  (t.d * t.d).type(), (t.d + t.d).type()   # decimal(15, 2), decimal(15, 2)
  for v in ['2.00', '12.34', '9999999999999.99']:
      con = duckdb.connect()
      con.register('t', pa.table({'d': pa.array([D(v)], pa.decimal128(15, 2))}))
      for e in (t.d * t.d, t.d + t.d):
          try:
              print(v, ibis.duckdb.from_connection(con).to_pyarrow(t.select(r=e)).to_pylist())
          except Exception as err:
              print(v, type(err).__name__, err)
  # 2.00: [{'r': Decimal('4.00')}], [{'r': Decimal('4.00')}]
  # 12.34: ArrowInvalid: Rescaling Decimal value would cause data loss; [{'r': Decimal('24.68')}]
  # 9999999999999.99: OutOfRangeException (DuckDB's 18-digit product); ArrowInvalid: Decimal value does not fit in precision 15
  ```

How sverify handles it:

- sverify's Ibis frontend keeps the exact result at the reference's type (a product at scale s1 + s2), a listed exception of D74 (ruling 297): where Ibis on DuckDB gives a value it is the frontend's, and where it raises at its own result cast the frontend gives the exact result.

Status: Seen on 12.0.0, the release uv.lock pins, with DuckDB 2.0.1; not yet checked against the latest release or searched upstream.

See: facts [duckdb-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-decimal-arith); files [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`python/tests/test_ibis_vs_duckdb.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_vs_duckdb.py).

Found by the D74 fuzz with decimal `*` added to its grammar (ruling 297, E1 and E2): 21 of 27 cases where Ibis on DuckDB raises and the reference gives a value.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above; d + d, d + e, e + d, 1 - d, d - 1, d \* 2, e \* d and -d of decimal(15,2) and decimal(5,2) at their bounds, at 5000000000000.00, and at 2.00 and 3.00


## IB-7: Ibis's Polars backend compiles `nunique` to Polars's `n_unique`, which counts NULL as a value; the SQL …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


Ibis's Polars backend compiles `nunique` to Polars's `n_unique`, which counts NULL as a value; the SQL backends skip it.

Reproduction:

- ``` python
  import ibis
  t = ibis.memtable({'k': [1, None, 1]})
  ibis.duckdb.connect().execute(t.k.nunique())   # 1
  ibis.polars.connect().execute(t.k.nunique())   # 2
  ```

How sverify handles it:

- Not reached by sverify, which translates to Polars itself; `python/tests/test_backend_semantics.py` pins the behaviour.

Status: Reproduces on Ibis 12.0.0, the latest release. ibis-project/ibis#12038 (an open PR) fixes it.

See: issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484); upstream <https://github.com/ibis-project/ibis/pull/12038>; files [`python/tests/test_backend_semantics.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_backend_semantics.py).

Found by the upstream-bug sweep of 2026-11-29: issue \#1484 (round 8, the Ibis differential) and python/tests/test_backend_semantics.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.1.0: the repro above, against Ibis's DuckDB backend
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main with Polars 2.2.0. ibis-project/ibis#12038 (open, awaiting review) already shows this case; nothing new to comment.


## IB-8: Ibis's Polars backend compiles `length` to `str.len_bytes()`, so it counts bytes on non-ASCII text, where …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


Ibis's Polars backend compiles `length` to `str.len_bytes()`, so it counts bytes on non-ASCII text, where DuckDB counts characters. `find` gave a byte offset too, up to Polars 2.1.0.

Reproduction:

- ``` python
  import ibis
  t = ibis.memtable({'s': ['héllo']})
  for be in ['duckdb', 'polars']:
      print(be, ibis.connect(f'{be}://').execute(t.select(n=t.s.length(), f=t.s.find('l'))).values.tolist())
  # duckdb [[5, 2]]   polars [[6, 2]] (Polars 2.1.0: [[6, 3]])
  ```

How sverify handles it:

- Not reached by sverify, which translates to Polars itself; `python/tests/test_backend_semantics.py` pins the behaviour.

Status: Reproduces for `length` on Ibis 12.0.0 and main: the Polars backend compiles `str.len_bytes()`. `find` gives the character offset since Polars 2.2.0. [ibis-project/ibis#10029](https://github.com/ibis-project/ibis/issues/10029) (open) proposes characters for `length`, and its table lists Polars as `str.len_chars()`, which Ibis does not use; worth a comment there about `length`.

See: issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484); upstream <https://github.com/ibis-project/ibis/issues/10029>; files [`python/tests/test_backend_semantics.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_backend_semantics.py).

Found by the upstream-bug sweep of 2026-11-29: issue \#1484 (round 8, the Ibis differential) and python/tests/test_backend_semantics.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.1.0: the repro above, against Ibis's DuckDB backend
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: On 12.0.0 and main: `length` still counts bytes on Polars (6), while `find` now gives 2 with Polars 2.2.0 (3 on 2.1.0), so only `length` is left. \#10029 is open; its table lists Polars as `str.len_chars()`, but Ibis compiles `str.len_bytes()` (`polars/compiler.py` L539).


## IB-9: Ibis's Polars backend gives -1 for `find` of a NULL string (`visit_StringFind` wraps it in …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


Ibis's Polars backend gives -1 for `find` of a NULL string (`visit_StringFind` wraps it in `when(is_null).then(-1)`); the SQL backends give NULL.

Reproduction:

- ``` python
  import ibis
  t = ibis.memtable({'s': [None]}, schema={'s': 'string'})
  ibis.duckdb.connect().execute(t.s.find('l'))   # [NaN]
  ibis.polars.connect().execute(t.s.find('l'))   # [-1]
  ```

How sverify handles it:

- Not reached by sverify, which translates to Polars itself; `python/tests/test_backend_semantics.py` pins the behaviour.

Status: Reproduces on Ibis 12.0.0, the latest release. ibis-project/ibis#12240 (an open PR) fixes it.

See: issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484); upstream <https://github.com/ibis-project/ibis/pull/12240>; files [`python/tests/test_backend_semantics.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_backend_semantics.py).

Found by the upstream-bug sweep of 2026-11-29: issue \#1484 (round 8, the Ibis differential) and python/tests/test_backend_semantics.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.1.0: the repro above, against Ibis's DuckDB backend
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: ibis-project/ibis#12240 (open, 2026-11-26) covers Polars returning -1 for NULL; nothing new to comment.


## IB-10: `StringValue.replace` replaces every occurrence on the SQL backends; Ibis's Polars backend replaces only …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


`StringValue.replace` replaces every occurrence on the SQL backends; Ibis's Polars backend replaces only the first.

Reproduction:

- ``` python
  import ibis
  t = ibis.memtable({'s': ['aXbXc']})
  ibis.duckdb.connect().execute(t.s.replace('X', '-'))   # ['a-b-c']
  ibis.polars.connect().execute(t.s.replace('X', '-'))   # ['a-bXc']
  ```

How sverify handles it:

- Not reached by sverify, which translates to Polars itself.

Status: Reproduces on Ibis 12.0.0, the latest release, with Polars 2.1.0. No upstream issue found.

See: issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484).

Found by the upstream-bug sweep of 2026-11-29: issue \#1484 (round 8, the Ibis differential) and python/tests/test_backend_semantics.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.1.0: the repro above, against Ibis's DuckDB backend
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main with Polars 2.1.0 and 2.2.0 ('a-bXc'). No duplicate.


## IB-11: `difference(distinct=False)` is `EXCEPT ALL`: `{1, 1, 2}` minus `{1}` is `{1, 2}`, as DuckDB gives


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


`difference(distinct=False)` is `EXCEPT ALL`: `{1, 1, 2}` minus `{1}` is `{1, 2}`, as DuckDB gives. Ibis's Polars backend gives `{2}`.

Reproduction:

- ``` python
  import ibis
  a = ibis.memtable({'x': [1, 1, 2]}); b = ibis.memtable({'x': [1]})
  ibis.duckdb.connect().execute(a.difference(b, distinct=False)).x.tolist()   # [1, 2]
  ibis.polars.connect().execute(a.difference(b, distinct=False)).x.tolist()   # [2]
  ```

How sverify handles it:

- Not reached by sverify, which translates to Polars itself.

Status: Reproduces on Ibis 12.0.0, the latest release, with Polars 2.1.0. No upstream issue found; ibis-project/ibis#11389 (closed) was the same flag on `intersect`.

See: issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484).

Found by the upstream-bug sweep of 2026-11-29: issue \#1484 (round 8, the Ibis differential) and python/tests/test_backend_semantics.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.1.0: the repro above, against Ibis's DuckDB backend
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main with Polars 2.1.0 and 2.2.0. No duplicate; `intersect(distinct=False)` looks the same in the code, not run.


## IB-12: `DuckDBType.from_string("DECIMAL(10)")` gives `decimal(10, 3)`: Ibis fills in its default scale


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


`DuckDBType.from_string("DECIMAL(10)")` gives `decimal(10, 3)`: Ibis fills in its default scale. DuckDB's `DECIMAL(p)` has scale 0 (`typeof(1::DECIMAL(10))` is `DECIMAL(10,0)`). A table's schema read from DuckDB is right; the type string is not.

Reproduction:

- ``` python
  import duckdb
  from ibis.backends.sql.datatypes import DuckDBType
  DuckDBType.from_string('DECIMAL(10)')                    # decimal(10, 3)
  duckdb.sql('SELECT typeof(1::DECIMAL(10))').fetchall()   # [('DECIMAL(10,0)',)]
  ```

How sverify handles it:

- `declared_types` (`_plugins.py`) reads a type's name with Ibis's mapper corrected: a `DECIMAL(p)` has scale 0, in a cast of the SQL lift, in `tables=`, a schema file, an ODCS contract and an OpenLineage event.

Status: Reproduces on Ibis 12.0.0, the latest release. No upstream issue found.

See: files [`python/src/sverify/_plugins.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_plugins.py), [`python/src/sverify/sql_lift/casts.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/casts.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in python/src/sverify/sql_lift/casts.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main: `decimal(10, 3)` for DuckDB's `DECIMAL(10,0)`. No duplicate.


## IB-13: As a window function, `first(include_null=False)` and `last(include_null=False)` compile to a plain …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


As a window function, `first(include_null=False)` and `last(include_null=False)` compile to a plain `FIRST_VALUE`/`LAST_VALUE` on DuckDB, so a NULL first value stays NULL.

Reproduction:

- ``` python
  import ibis
  t = ibis.memtable({'g': [1, 1, 1], 'o': [1, 2, 3], 'x': [None, 5, 6]})
  w = ibis.window(group_by='g', order_by='o')
  ibis.duckdb.connect().execute(t.select(f=t.x.first(include_null=False).over(w))).f.tolist()
  # [nan, nan, nan]: 5 expected; the SQL is FIRST_VALUE(x) without IGNORE NULLS
  ```

How sverify handles it:

- sverify's Ibis frontend writes `first`/`last` over a window itself (`ibis_substrait/windows.py`).

Status: Reproduces on Ibis 12.0.0, the latest release. ibis-project/ibis#11311 (an open PR) forwards `include_null` to `FirstValue`.

See: upstream <https://github.com/ibis-project/ibis/pull/11311>; files [`python/src/sverify/ibis_substrait/windows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/windows.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in python/src/sverify/ibis_substrait/windows.py.

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main. Draft PR ibis-project/ibis#11311 (conflicting, last updated 2026-01-26) covers it; nothing new to comment.


## IB-14: `ibis.to_sql` or `execute` of an expression with an `ibis.param` given no value raises \`KeyError: …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


`ibis.to_sql` or `execute` of an expression with an `ibis.param` given no value raises `KeyError: <ScalarParameter object …>`, with no message naming the parameter.

Reproduction:

- ``` python
  import ibis
  t = ibis.memtable({'o': [1, 2]})
  ibis.to_sql(t.filter(t.o > ibis.param('int64')), dialect='duckdb')
  # KeyError: <ibis.expr.operations.generic.ScalarParameter object at 0x…>
  ```

How sverify handles it:

- sverify catches it and names the parameter (`contracts.py`, \#440).

Status: Reproduces on Ibis 12.0.0, the latest release. Minor: an unhelpful error. No upstream issue found; ibis-project/ibis#11566 (open) asks about exporting parameters.

See: issues [\#440](https://github.com/AlexanderNenninger/sverify/issues/440); files [`python/src/sverify/contracts.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/contracts.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in python/src/sverify/contracts.py.

- Checked 2026-11-29 against ibis-framework 12.0.0: to_sql and execute
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main: a bare `KeyError`. No duplicate; related: \#11566.


## IB-15: Ibis types `d1 - d2` of two dates as `interval('D')` and compiles it to DuckDB's `-`, which gives a BIGINT …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis types `d1 - d2` of two dates as `interval('D')` and compiles it to DuckDB's `-`, which gives a BIGINT of days. A comparison with an interval then fails to bind.

Reproduction:

- ``` python
  import datetime, ibis
  t = ibis.memtable({'d': [datetime.date(2024, 1, 10)]})
  ibis.duckdb.connect().execute(t.filter(t.d - ibis.date(2024, 1, 1) > ibis.interval(days=3)))
  # BinderException: Cannot compare values of type BIGINT and type INTERVAL
  ```

How sverify handles it:

- The coverage cases mark it as having no DuckDB SQL from Ibis (`coverage_cases/temporal.py`).

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. No upstream issue found.

See: files [`python/tools/sverify_dev/coverage_cases/temporal.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/coverage_cases/temporal.py).

Found by the upstream-bug sweep of 2026-11-29: python/tools/sverify_dev/coverage_cases/temporal.py (NO_DUCKDB_SQL).

- Checked 2026-11-29 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above
- Checked 2026-11-30 against ibis-framework 12.0.0, ibis main 6d40f963, duckdb 2.0.1, polars 2.2.0: Reproduces on 12.0.0 and main: the BinderException comparing BIGINT and INTERVAL. No duplicate.


## IB-16: The Polars compiler translates `ops.TimestampNow` to `pl.lit(datetime.datetime.now())` and `ops.DateNow` …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


The Polars compiler translates `ops.TimestampNow` to `pl.lit(datetime.datetime.now())` and `ops.DateNow` to `pl.lit(datetime.date.today())`, one Python call per occurrence while it compiles. Two reads of `ibis.now()` in one query are two values, about 100 µs apart, where Ibis's SQL backends write `CURRENT_TIMESTAMP`, one value per statement, and Polars's own SQL takes one time per statement.

Reproduction:

- ``` python
  import ibis, polars as pl
  con = ibis.polars.connect()
  t = con.create_table('t', pl.DataFrame({'x': [1]}))
  r = con.to_polars(t.mutate(a=ibis.now(), b=ibis.now()))
  print(r['a'][0] == r['b'][0])
  # False: a and b differ by about 100 µs
  ```

How sverify handles it:

- [verify](../reference/verify.md#sverify.verify) refuses `ibis.now()` and `ibis.today()` under `semantics="polars"` and on tables bound to Polars, citing the fact (`sverify._context._refuse_per_call`, ruling 386, K4): the context source holds one value per run, where the user's query reads several.

Status: Reproduces on Ibis 12.0.0, the latest release, with Polars 2.2.0; main (f836ea6e) compiles it the same way. No upstream issue found.

See: facts [polars-current-timestamp-per-query](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-current-timestamp-per-query); files [`python/src/sverify/_context.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_context.py), [`python/tests/test_context.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_context.py).

Found by \#1098 step 1 (ruling 386, K4): engines/polars/probes/current_timestamp_per_query.py.

- Checked 2026-12-10 against ibis-framework 12.0.0, ibis main f836ea6e, polars 2.2.0: The probe on homelab: a != b by 80 to 104 µs over four runs. main's compiler.py has the same translation. No duplicate among Ibis's issues.


## IB-17: Ibis's DuckDB compiler (`visit_NonNullLiteral`) builds `sge.Interval` with `unit` a Python string, where …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis's DuckDB compiler (`visit_NonNullLiteral`) builds `sge.Interval` with `unit` a Python string, where SQLGlot types it `Expr | None` and Ibis's base compiler passes `sge.Var`. Pure SQLGlot writes it anyway; its compiled build (`sqlglot[c]`) checks the type in `TimeUnit.unit` and raises `TypeError: sqlglot.expressions.core.Expr or None object expected; got str`, so every interval literal fails on DuckDB. The ClickHouse compiler (`visit_NonNullLiteral`) and the PySpark one (`visit_TimestampRange`) pass the same string, but each fails earlier under the compiled build for other reasons (ClickHouse: "interpreted classes cannot inherit from compiled"; PySpark's `_build_sequence`: a `Bracket` where a `Func` is expected).

Reproduction:

- ``` python
  # uv run --no-project --with 'ibis-framework[duckdb]==12.0.0' --with 'sqlglot[c]==30.35.0' python
  import ibis
  t = ibis.table({'d': 'date'}, name='t')
  ibis.to_sql(t.select(e=t.d + ibis.interval(days=1)), dialect='duckdb')
  # TypeError: sqlglot.expressions.core.Expr or None object expected; got str
  # dialect='postgres' writes it
  ```

How sverify handles it:

- sverify does not depend on `sqlglot[c]`, so its users get pure SQLGlot and the bug is not reached. The lift itself runs under either build (#3513); the compiled build's speed (about 1.5x on the lift) waits on this fix.

Status: Reproduces on Ibis 12.0.0, the latest release, with SQLGlot's compiled build (sqlglotc 30.35.0); Ibis main has the same code. No open issue in Ibis or SQLGlot reports it. Exit: once an Ibis release passes the unit as a node, sverify can depend on `sqlglot[c]` (#3205).

See: issues [\#1787](https://github.com/AlexanderNenninger/sverify/issues/1787), [\#3205](https://github.com/AlexanderNenninger/sverify/issues/3205); files [`python/scripts/bench/bench_lift.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/scripts/bench/bench_lift.py).

Found by \#3205 and \#3513: the fast suite under the compiled build fails every Ibis query with an interval.

- Checked 2026-12-12 against ibis-framework 12.0.0, ibis main f836ea6e, sqlglot 30.35.0, sqlglotc 30.35.0: ../sverify-upstream-reports/repros/IB-17.py; ibis/backends/sql/compilers/duckdb.py on main passes the same string unit. No match in ibis-project/ibis or tobymao/sqlglot issues for sqlglotc, sqlglot\[c\] or the error text.


## IB-18: Ibis infers a wider result type for integer arithmetic than its operands (`int8 + 1` is `int16`, \`int32 + …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


Ibis infers a wider result type for integer arithmetic than its operands (`int8 + 1` is `int16`, `int32 + 1` is `int64`), but its DuckDB SQL writes the plain operator, and DuckDB gives an integer literal the operand's type where it fits (duckdb-coerce-int-literal-width). The sum is computed at the operand's width and raises past it, a value Ibis's own result type holds.

Reproduction:

- ``` python
  import ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'a': pa.array([127], pa.int8())}))
  (t.a + 1).type()  # int16
  ibis.duckdb.connect().execute(t.select(x=t.a + 1))
  # OutOfRangeException: Overflow in addition of INT8 (127 + 1)!
  ```

How sverify handles it:

- The frontend computes at the type Ibis infers, 64 bits in the model and the written plan (F114), and gives the exact value; D74 lists it as an exception (ruling 465). A cast of an operand to the result type in the Ibis expression makes Ibis on DuckDB agree. The Ibis fuzz skips the class by its cause.

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. Ibis main and its issues not checked yet: the maintainer does that before filing.

See: facts [duckdb-coerce-int-literal-width](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-coerce-int-literal-width); issues [\#4342](https://github.com/AlexanderNenninger/sverify/issues/4342); files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`docs/portable-semantics.md`](../semantics/portable-semantics.md), [`python/tests/test_ibis_vs_duckdb.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_vs_duckdb.py).

Found by Codex's review of the Ibis producer (2026-12).

- Checked 2026-12-19 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above, at int8, int16 and int32, with `+`, `-` and `*` (test_row_11)


## IB-19: Ibis declares `ts.epoch_seconds()` as `int32`, and `execute` converts a result to it, truncating toward zero


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


Ibis declares `ts.epoch_seconds()` as `int32`, and `execute` converts a result to it, truncating toward zero. Its DuckDB SQL, `EPOCH(CAST(ts AS TIMESTAMP))`, is a double, so inside an expression the fraction of the second stays: a filter on `epoch_seconds() == 0` drops a timestamp half a second past the epoch.

Reproduction:

- ``` python
  import datetime as dt, ibis
  t = ibis.memtable({'ts': [dt.datetime(1970, 1, 1, 0, 0, 0, 500000)]})
  ibis.duckdb.connect().execute(t.select(x=t.ts.epoch_seconds()))  # 0
  ibis.duckdb.connect().execute(t.filter(t.ts.epoch_seconds() == 0))  # no rows
  ```

How sverify handles it:

- The frontend reads `epoch_seconds` as the integer Ibis declares, truncated toward zero, inside an expression as at the result; D74 lists the difference inside an expression (ruling 466). Truncating the timestamp to seconds first makes both agree.

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. Ibis main and its issues not checked yet: the maintainer does that before filing.

See: issues [\#4347](https://github.com/AlexanderNenninger/sverify/issues/4347); files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`docs/portable-semantics.md`](../semantics/portable-semantics.md).

Found by Codex's review of the Ibis producer (2026-12).

- Checked 2026-12-19 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above (test_row_12)


## IB-20: Ibis declares `d.mean()` of a `decimal(10, 2)` as `decimal(10, 2)`


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


Ibis declares `d.mean()` of a `decimal(10, 2)` as `decimal(10, 2)`. Its DuckDB SQL is `AVG(d)`, a double: inside an expression the comparison is of the double (`AVG(d) > 0.333333` is true for 0, 0, 1), and at the result `execute` rounds it to the declared scale (`0.33`).

Reproduction:

- ``` python
  import decimal, ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'d': pa.array([decimal.Decimal(v) for v in '001'], pa.decimal128(10, 2))}))
  t.d.mean().type()  # Decimal(precision=10, scale=2)
  ibis.duckdb.connect().execute(t.aggregate(x=t.d.mean() > 0.333333))  # True
  ibis.duckdb.connect().execute(t.aggregate(m=t.d.mean()))  # 0.33
  ```

How sverify handles it:

- The frontend reads a decimal `mean` as a decimal, the exact mean at four more places (`0.333333`), inside an expression as at the result; D74 lists it as an exception (ruling 466). Casting the mean to that type, `decimal(14, 6)` here, makes both agree; a cast to the declared `decimal(10, 2)` does not, since Ibis drops it.

Status: Covered by [ibis-project/ibis#12209](https://github.com/ibis-project/ibis/issues/12209) (open), with a fix in [ibis-project/ibis#12211](https://github.com/ibis-project/ibis/pull/12211) (open) that types the mean `float64`. Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1.

See: issues [\#4348](https://github.com/AlexanderNenninger/sverify/issues/4348); upstream <https://github.com/ibis-project/ibis/issues/12209>, <https://github.com/ibis-project/ibis/pull/12211>; files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`docs/portable-semantics.md`](../semantics/portable-semantics.md).

Found by Codex's review of the Ibis producer (2026-12).

- Checked 2026-12-19 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above (test_row_13)


## IB-21: Ibis types `d * f`, of a `decimal(10, 2)` `d` and a `float64` `f`, as `decimal(10, 2)`, the operands' …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


Ibis types `d * f`, of a `decimal(10, 2)` `d` and a `float64` `f`, as `decimal(10, 2)`, the operands' highest-precedence type. Its DuckDB SQL, `d * f`, is a DOUBLE, and `execute` rounds that double to the declared decimal at the result: `0.75 * 0.5` returns `0.38`. Inside an expression the double stays, so a filter and the result read different values.

Reproduction:

- ``` python
  import decimal, ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'d': pa.array([decimal.Decimal('0.75')], pa.decimal128(10, 2)), 'f': [0.5]}))
  print((t.d * t.f).type())  # decimal(10, 2)
  ibis.duckdb.connect().execute(t.select(x=t.d * t.f))  # 0.38
  ibis.duckdb.connect().execute(t.filter(t.d * t.f > 0.376))  # no rows
  ```

How sverify handles it:

- The frontend returns the double its plan computes, as Ibis's DuckDB SQL does, and `Report.output` states it as `float64`; D74 lists the difference at the result (ruling 467).

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. Ibis main and its issues not checked yet: the maintainer does that before filing.

See: issues [\#4352](https://github.com/AlexanderNenninger/sverify/issues/4352); files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`docs/portable-semantics.md`](../semantics/portable-semantics.md).

Found by Codex's review of the Ibis producer (2026-12).

- Checked 2026-12-19 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above (test_row_16)


## IB-22: `n.cast("interval('s')")` of an `int64` column compiles to `TO_SECONDS(CAST(n AS INTEGER))`, so a count …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


`n.cast("interval('s')")` of an `int64` column compiles to `TO_SECONDS(CAST(n AS INTEGER))`, so a count past 32 bits raises DuckDB's conversion error, though the interval itself fits.

Reproduction:

- ``` python
  import datetime as dt, ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'n': pa.array([3_000_000_000], pa.int64()), 'ts': pa.array([dt.datetime(2000, 1, 1)], pa.timestamp('us'))}))
  ibis.duckdb.connect().execute(t.select(x=t.ts + t.n.cast("interval('s')")))  # ConversionException: out of range for INT32
  ```

How sverify handles it:

- The frontend reads the cast as the count of seconds at 64 bits and adds it; D74 lists the input where Ibis on DuckDB raises (ruling 467).

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. Ibis main and its issues not checked yet: the maintainer does that before filing.

See: issues [\#4352](https://github.com/AlexanderNenninger/sverify/issues/4352); files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`docs/portable-semantics.md`](../semantics/portable-semantics.md).

Found by Codex's review of the Ibis producer (2026-12).

- Checked 2026-12-19 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above (test_row_18)


## IB-23: `e.as_timestamp("us")` of an integer of microseconds raises `'us' unit is not supported!` at compile time …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


`e.as_timestamp("us")` of an integer of microseconds raises `'us' unit is not supported!` at compile time on the DuckDB backend, which has `make_timestamp(us)`; the Polars backend gives the instant.

Reproduction:

- ``` python
  import ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'e': pa.array([1_700_000_000_123_456], pa.int64())}))
  ibis.duckdb.connect().execute(t.select(x=t.e.as_timestamp('us')))  # UnsupportedOperationError
  ```

How sverify handles it:

- The frontend gives the instant, in the reference's own unit (D61); D74 lists it (ruling 467).

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. Ibis main and its issues not checked yet: the maintainer does that before filing.

See: issues [\#4352](https://github.com/AlexanderNenninger/sverify/issues/4352); files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md), [`docs/portable-semantics.md`](../semantics/portable-semantics.md).

Found by Codex's review of the Ibis producer (2026-12).

- Checked 2026-12-19 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above (test_row_19)


## IB-24: `x.last(include_null=False).over(w)` and `x.first(include_null=False).over(w)` give NULL where the frame's …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


`x.last(include_null=False).over(w)` and `x.first(include_null=False).over(w)` give NULL where the frame's last (first) value is NULL, as with `include_null=True`. The SQL rewrite `first_to_firstvalue` (`ibis/backends/sql/rewrites.py`) turns the window's `First` or `Last` into `FirstValue(arg)` or `LastValue(arg)` and drops `include_null`, so the SQL has no `IGNORE NULLS`. Outside a window, the DuckDB compiler (`visit_First`, `visit_Last`) filters the NULLs out.

Reproduction:

- ``` python
  import ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'i': [1, 2, 3], 'x': pa.array([10, None, None], pa.int64())}))
  expr = t.select(t.i, v=t.x.last(include_null=False).over(ibis.cumulative_window(order_by=t.i)))
  ibis.duckdb.connect().execute(expr.order_by('i'))['v'].tolist()  # [10.0, nan, nan]; expected [10, 10, 10]
  ibis.to_sql(expr, dialect='duckdb')  # LAST_VALUE("t0"."x") OVER (...), no IGNORE NULLS
  ```

How sverify handles it:

- The frontend reads a window's `first` and `last` as Ibis's SQL computes them, keeping NULLs, whatever `include_null` says (D74: Ibis on DuckDB is the anchor, and the two agree). Outside a window it skips NULLs, as Ibis does.

Status: Covered by [ibis-project/ibis#11726](https://github.com/ibis-project/ibis/issues/11726) (open, no fix yet), which reports it on BigQuery. The cause is in the shared rewrite, so DuckDB and every SQL backend have it; that is worth a comment there. Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1, and Ibis main (faa3de85) has the same rewrite.

See: issues [\#4352](https://github.com/AlexanderNenninger/sverify/issues/4352); upstream <https://github.com/ibis-project/ibis/issues/11726>; files [`python/tests/test_ibis_d74_rows.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_d74_rows.py), [`docs/decisions.md`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md).

Found by The SQL-lift lane, comparing a lifted `LAST_VALUE` with Ibis on DuckDB (2026-12-19).

- Checked 2026-12-19 against ibis-framework 12.0.0, ibis main faa3de85, duckdb 2.0.1: the repro above (test_ibis_d74_rows.py::test_first_and_last_over_a_window_keep_nulls); ibis/backends/sql/rewrites.py on main drops include_null in first_to_firstvalue. Issues searched for include_null, first_value and IGNORE NULLS.


## IB-25: A Python `Decimal` literal has the type `decimal` without a precision, and the SQL backends write it at …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


A Python `Decimal` literal has the type `decimal` without a precision, and the SQL backends write it at the dialect's default: `t.h >= Decimal('1.1234')` is `CAST(1.1234 AS DECIMAL(18, 3))` on DuckDB and Trino, `DECIMAL(10, 0)` on MySQL and `DECIMAL(38, 9)` on Snowflake, which round the number, so the comparison is another one. A literal with its type (`ibis.literal(v, type='decimal(5,4)')`) is written exactly, but a comparison with a column of fewer decimal places then raises `IbisTypeError`.

Reproduction:

- ``` python
  import ibis, pyarrow as pa
  from decimal import Decimal as D
  t = ibis.memtable(pa.table({'h': pa.array([D('1.1231')], pa.decimal128(12, 4))}))
  t.filter(t.h >= D('1.1234')).count().execute()   # 1; 1.1231 is less
  print(ibis.to_sql(t.filter(t.h >= D('1.1234'))))  # ... >= CAST(1.1234 AS DECIMAL(18, 3))
  ```

How sverify handles it:

- `ibis_substrait.numbers` gives each number of a condition that Ibis runs or writes a type that holds it, and widens the value a finer number is compared with, by the plan's exact type. Plans sverify writes read the value itself.

Status: Seen on Ibis 12.0.0, the latest release sverify allows, with DuckDB 2.0.1. Not yet searched upstream.

See: issues [\#5146](https://github.com/AlexanderNenninger/sverify/issues/5146); files [`python/src/sverify/ibis_substrait/numbers.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/numbers.py), [`python/tests/test_exact_decimals.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_exact_decimals.py).

Found by the check of the paths beside \#5144 (#5146).

- Checked 2026-12-22 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above; the SQL text for MySQL, Trino, Postgres and Snowflake


## IB-26: The Polars backend runs [asof_join](../reference/asof_join.md#sverify.asof_join) with `>` as `>=` and with `<` as `<=`: it calls Polars's `join_asof` …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


The Polars backend runs [asof_join](../reference/asof_join.md#sverify.asof_join) with `>` as `>=` and with `<` as `<=`: it calls Polars's `join_asof` with only a direction, and exact matches stay allowed (`allow_exact_matches`).

Reproduction:

- ``` python
  import ibis
  l = ibis.memtable({'t': [5]})
  r = ibis.memtable({'t': [4, 5], 'y': [40, 50]})
  e = l.asof_join(r, l.t > r.t)
  ibis.duckdb.connect().to_pyarrow(e).to_pylist()  # [{'t': 5, 't_right': 4, 'y': 40}]
  ibis.polars.connect().to_pyarrow(e).to_pylist()  # [{'t': 5, 't_right': 5, 'y': 50}]: 40 expected
  ```

How sverify handles it:

- sverify writes the as-of join itself on every engine (`plan_json.asof_rel`), so its Polars run gives DuckDB's rows.

Status: Reproduces on Ibis 12.0.0, the latest release. A search of ibis-project/ibis for "asof polars" on 2026-12-23 found no issue.

See: files [`python/src/sverify/ibis_substrait/relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/relations.py).

Found by comparing Ibis's [asof_join](../reference/asof_join.md#sverify.asof_join) on DuckDB and Polars for the Ibis producer's rule (#60).

- Checked 2026-12-23 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.2.0: the repro above


## IB-27: Ibis types `f + 0.1`, `f / 2` and `f.fill_null(0.1)` of a `float32` column `f` as `float64`, and compares …


<span class="lg-dot lg-dot-closed">unverified</span> Ibis 12.0.0 bug


Ibis types `f + 0.1`, `f / 2` and `f.fill_null(0.1)` of a `float32` column `f` as `float64`, and compares `f == 0.1` at `float64`. Its DuckDB SQL writes the constant as a bare `0.1`, a DECIMAL, which DuckDB brings to a FLOAT beside the column. (A constant it writes with an exponent, such as `1e-05`, is a DOUBLE on DuckDB, so `f + 1e-05` is computed in double there.) So the sum of the float32 0.7 and 0.1 is 0.800000011920929 on DuckDB and 0.799999988079071 on Polars and PySpark, and `f == 0.7` holds on DuckDB only. `ibis.literal(0.1, 'float32')` loses its type the same way: PySpark reads the `0.1` it writes as a DECIMAL and compares at DOUBLE. Beside an integer column the same bare `0.1` makes DuckDB compute a DECIMAL: `i * 0.1 == 0.3` holds for 3 on DuckDB and not where it is computed in double, as on Polars.

Reproduction:

- ``` python
  import ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'f': pa.array([0.7], pa.float32())}))
  e = t.select(x=t.f + 0.1)
  print(e.x.type())  # float64
  ibis.duckdb.connect().to_pyarrow(e).to_pylist()  # [{'x': 0.800000011920929}]
  ibis.polars.connect().to_pyarrow(e).to_pylist()  # [{'x': 0.799999988079071}]
  len(ibis.duckdb.connect().to_pyarrow(t.filter(t.f == 0.7)))  # 1
  len(ibis.polars.connect().to_pyarrow(t.filter(t.f == 0.7)))  # 0
  n = ibis.memtable(pa.table({'i': pa.array([3], pa.int64())}))
  len(ibis.duckdb.connect().to_pyarrow(n.filter(n.i * 0.1 == 0.3)))  # 1
  len(ibis.polars.connect().to_pyarrow(n.filter(n.i * 0.1 == 0.3)))  # 0
  ```

How sverify handles it:

- The Ibis front end follows Ibis on DuckDB (rulings 539 and 540): a constant beside a float32 is rounded to a float32 in comparisons and in `coalesce`, `ifelse`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) and the like, and arithmetic on a float32 is refused, naming `.cast('float64')` on the column. Integers with such a constant are the DECIMAL DuckDB computes, given as a double at the plan's output (ruling 549). If Ibis writes the constant as a DOUBLE one day, the anchor moves with the pinned version: the comparisons go back to double, and the refusal can be lifted.

Status: Reproduces on Ibis 12.0.0, the release uv.lock pins, with DuckDB 2.0.1 and Polars 2.2.0. Ibis main and its issues not checked yet: the maintainer does that before filing.

See: facts [duckdb-coerce-real](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-coerce-real), [duckdb-coerce-int-decimal](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-coerce-int-decimal); issues [\#5483](https://github.com/AlexanderNenninger/sverify/issues/5483), [\#5507](https://github.com/AlexanderNenninger/sverify/issues/5507), [\#5616](https://github.com/AlexanderNenninger/sverify/issues/5616); files [`python/src/sverify/ibis_substrait/_base.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/_base.py), [`python/src/sverify/ibis_substrait/core.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/core.py), [`python/tests/test_float32.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_float32.py), [`python/tests/test_ibis_exact_constants.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_exact_constants.py).

Found by a random comparison of `bucket` with Ibis on DuckDB (#5449).

- Checked 2026-12-24 against ibis-framework 12.0.0, duckdb 2.0.1, polars 2.2.0: the repro above; the PySpark values from the table on \#5483 (PySpark 4.3.0)


## IB-28: Ibis types a product of two decimals as the factor of the higher precedence: `decimal(9, 2)` for a …


<span class="lg-dot lg-dot-closed">duplicate</span> Ibis 12.0.0 bug


Ibis types a product of two decimals as the factor of the higher precedence: `decimal(9, 2)` for a `decimal(9, 2)` times a `decimal(4, 2)`, where DuckDB computes a `DECIMAL(13, 4)`. `Value.cast` returns the value itself when the target is the stated type, so `(a * b).cast("decimal(9, 2)")` is `a * b`, without a message, and the SQL doesn't round. A sum or a comparison of it then uses all four places. The same rule drops a cast of a decimal `mean` to the column's type (IB-20).

Reproduction:

- ``` python
  import decimal, ibis, pyarrow as pa
  d = lambda p, *v: pa.array([decimal.Decimal(x) for x in v], pa.decimal128(p, 2))
  t = ibis.memtable(pa.table({'a': d(9, '1.15', '1.15', '1.16'), 'b': d(4, '1.15', '1.15', '1.15')}))
  fee = t.a * t.b
  type(fee.cast('decimal(9, 2)').op())  # Multiply: no cast
  con = ibis.duckdb.connect()
  con.execute(fee.cast('decimal(9, 2)').sum())  # 3.98, expected 1.32 + 1.32 + 1.33 = 3.97
  con.execute(fee.cast('decimal(12, 2)').sum())  # 3.97
  ```

How sverify handles it:

- The cast is gone from the expression, so sverify computes the product with all its places, as Ibis's DuckDB SQL does. A cast to a type with more whole digits than both factors have together stays, and always fits: `(a * b).cast("decimal(12, 2)")`. When a release of Ibis keeps the cast, `test_ibis_dropped_cast.py` fails: the docs row goes, and D74's row on a decimal `mean` is looked at again (ruling 558).

Status: The cause is [ibis-project/ibis#12209](https://github.com/ibis-project/ibis/issues/12209) (open): a product of two decimals has the wider factor's type. The dropped cast isn't mentioned there; that is worth a comment. [ibis-project/ibis#12211](https://github.com/ibis-project/ibis/pull/12211) (open) gives the product the sum of the factors' digits and places, after which such a cast stays. Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. Ibis main (08b55b005) has the same two rules.

See: issues [\#5686](https://github.com/AlexanderNenninger/sverify/issues/5686), [\#5685](https://github.com/AlexanderNenninger/sverify/issues/5685); upstream <https://github.com/ibis-project/ibis/issues/12209>, <https://github.com/ibis-project/ibis/pull/12211>; files [`python/tests/test_ibis_dropped_cast.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_dropped_cast.py), [`docs/portable-semantics.md`](../semantics/portable-semantics.md).

Found by testing \#5682.

- Checked 2026-12-25 against ibis-framework 12.0.0, ibis main 08b55b005, duckdb 2.0.1: the repro above; on main, `Value.cast` and `numeric_like` read, not run. Titles of issues and PRs searched for decimal multiply, cast, precision, scale and mean.


## IB-29: `DuckDBType.from_string("TIMETZ")` gives `time`, and so does the schema of a DuckDB table with such a column


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


`DuckDBType.from_string("TIMETZ")` gives `time`, and so does the schema of a DuckDB table with such a column. DuckDB compares and orders a `TIMETZ` with its offset, so the type hides that the values are not plain times.

Reproduction:

- ``` python
  import ibis
  from ibis.backends.sql.datatypes import DuckDBType
  DuckDBType.from_string('TIMETZ')    # time
  con = ibis.duckdb.connect()
  con.raw_sql('CREATE TABLE t(z TIMETZ)')
  con.table('t').schema()             # z: time
  ```

How sverify handles it:

- `declared_types` (`_plugins.py`) reads the name as `_enums.ZonedTime`, which `type_json` refuses. A DuckDB table is refused by the type DuckDB declares (`sverify_duckdb.declared`).

Status: Reproduces on Ibis 12.0.0. Not checked against Ibis main, and upstream issues not searched yet.

See: facts [duckdb-timetz-order](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-timetz-order); files [`python/src/sverify/_plugins.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_plugins.py), [`python/src/sverify/_enums.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_enums.py), [`engines/duckdb/src/sverify_duckdb/declared.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/declared.py).

Found by \#5651.

- Checked 2026-12-25 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above


## IB-30: Ibis declares `d.sign()` of a `decimal(5, 2)` as `decimal(5, 2)`


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis declares `d.sign()` of a `decimal(5, 2)` as `decimal(5, 2)`. Its DuckDB SQL is `SIGN(d)`, a `TINYINT`. The number is the same, and its text is not: `d.sign().cast('string')` is `'1'` where the declared type has `'1.00'`.

Reproduction:

- ``` python
  import decimal, ibis, pyarrow as pa
  t = ibis.memtable(pa.table({'d': pa.array([decimal.Decimal('1.25')], pa.decimal128(5, 2))}))
  t.d.sign().type()  # Decimal(precision=5, scale=2)
  con = ibis.duckdb.connect()
  con.execute(t.select(x=t.d.sign().cast('string')))  # '1'
  con.raw_sql('SELECT typeof(sign(1.25::DECIMAL(5, 2)))').fetchall()  # [('TINYINT',)]
  ```

How sverify handles it:

- The Ibis frontend reads the sign at the declared type, whose value is the same, and refuses its text (`refuse_text`). A cast to a decimal type of another precision or scale first makes both agree.

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. A search of the open and closed issues for the sign of a decimal found none; [ibis-project/ibis#12209](https://github.com/ibis-project/ibis/issues/12209) (open) is the same cause for `mean` and products. Not checked against Ibis main.

See: issues [\#6774](https://github.com/AlexanderNenninger/sverify/issues/6774); files [`python/src/sverify/ibis_substrait/_base.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/_base.py), [`python/tests/test_ibis_decimal_texts.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_decimal_texts.py).

Found by the review of \#6759.

- Checked 2026-12-30 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above, and test_ibis_decimal_texts.py


## IB-31: Ibis brackets the operands of a binary operator only where they are binary themselves or a null test


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis brackets the operands of a binary operator only where they are binary themselves or a null test. `(~k) % 5` is written `~k % 5`, which DuckDB reads as `~(k % 5)`; `~(k & m)` as `~k & m`, read as `(~k) & m`; `q == k.identical_to(m)` as `q = k IS NOT DISTINCT FROM m`, read as `(q = k) IS NOT DISTINCT FROM m`; and `(~q) < q` of booleans as `NOT (q) < q`, read as `NOT (q < q)`. `identical_to`, `isin` and `between` bracket none of their operands, so a comparison, `&`, `|` or `~` below one is read otherwise, or DuckDB raises. Ibis builds SQLGlot's tree without the `Paren` nodes, and SQLGlot prints what the tree holds, so the parentheses are Ibis's to add. Unary minus is bracketed and `**` is a function: both are right. `ibis.coalesce(x)` around the operand avoids the fault, and a `.cast` to its own type doesn't, since Ibis drops it.

Reproduction:

- ``` python
  import ibis, pyarrow as pa
  con = ibis.duckdb.connect()
  t = con.create_table('t', ibis.memtable(pa.table({'k': [4], 'm': [3], 'q': [False]})))
  con.execute(t.select(x=(~t.k) % 5))  # -5; ~4 is -5, and -5 % 5 is 0
  con.execute(t.select(x=~(t.k & t.m)))  # 3; 4 & 3 is 0, and ~0 is -1
  con.execute(t.select(x=t.q == t.k.identical_to(t.m)))  # False; both sides are False
  ```

How sverify handles it:

- A plan has the expression as it is built. For a condition that Ibis runs or writes, `_bracketed` (`ibis_substrait/numbers.py`) puts such an operand in a cast to its own type, and in parentheses in a text.

Status: Reproduces on Ibis 12.0.0, the latest release, with DuckDB 2.0.1. A search of the issues for lost parentheses and operator precedence found [ibis-project/ibis#9975](https://github.com/ibis-project/ibis/issues/9975) (closed), about binary operators, and none for these operands. Not checked against Ibis main.

See: issues [\#6779](https://github.com/AlexanderNenninger/sverify/issues/6779), [\#6786](https://github.com/AlexanderNenninger/sverify/issues/6786); files [`python/src/sverify/ibis_substrait/numbers.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/numbers.py), [`python/tests/test_condition_parentheses.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_condition_parentheses.py).

Found by the operator sweep for \#6774, and \#6779.

- Checked 2026-12-31 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above, and 11,000 pairs of nested operators over nine rows


## IB-32: Ibis writes a map's `.length()` as DuckDB's `CARDINALITY`, a UBIGINT, with no cast, and types it `int64`


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis writes a map's `.length()` as DuckDB's `CARDINALITY`, a UBIGINT, with no cast, and types it `int64`. `~` of it, a minus and a difference below zero are then computed unsigned: `~m.length()` of a map of two is 18446744073709551613, and `-m.length()` raises. A list's length is `ARRAY_LENGTH`, a BIGINT, and is right.

Reproduction:

- ``` python
  import ibis
  m = ibis.map({'x': 1, 'y': 2})
  con = ibis.duckdb.connect()
  con.execute((~m.length()) < 0)  # False; ~2 is -3
  con.execute(-m.length())  # Out of Range Error: Overflow in negation of numeric value!
  ```

How sverify handles it:

- A plan refuses a map's length. For a condition that Ibis runs, `_run` (`ibis_substrait/numbers.py`) casts it to `int64`.

Status: Reproduces on Ibis 12.0.0 with DuckDB 2.0.1. Ibis's issues weren't searched for a duplicate, and Ibis main wasn't checked.

See: issues [\#6795](https://github.com/AlexanderNenninger/sverify/issues/6795); files [`python/src/sverify/ibis_substrait/numbers.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/ibis_substrait/numbers.py), [`python/tests/test_condition_parentheses.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_condition_parentheses.py).

Found by the review of \#6794, and \#6795.

- Checked 2026-12-31 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above


## IB-33: `con.sql(query)` on DuckDB reads the query's schema with `fetch_arrow_table()`, which DuckDB 2.0 removed …


<span class="lg-dot lg-dot-settled">fixed upstream</span> Ibis 12.0.0 bug fixed in 13.0.0 (unreleased)


`con.sql(query)` on DuckDB reads the query's schema with `fetch_arrow_table()`, which DuckDB 2.0 removed from its connection, and raises `AttributeError`.

Reproduction:

- ``` python
  import ibis
  ibis.duckdb.connect().sql('SELECT 1 AS x')
  # AttributeError: '_duckdb.DuckDBPyConnection' object has no attribute 'fetch_arrow_table'
  ```

How sverify handles it:

- The check of a computed column's type on the caller's own connection (`check_values_there`) asks DuckDB's `typeof` for each value, and doesn't read the query's schema ([\#6905](https://github.com/AlexanderNenninger/sverify/issues/6905)).

Status: Fixed on Ibis's main by [\#12001](https://github.com/ibis-project/ibis/pull/12001), merged 2026-05-12, which reads the schema with `to_arrow_table`. 12.0.0, the latest release, still fails with DuckDB 2.0.1.

See: issues [\#6898](https://github.com/AlexanderNenninger/sverify/issues/6898), [\#6905](https://github.com/AlexanderNenninger/sverify/issues/6905); upstream <https://github.com/ibis-project/ibis/pull/12001>; files [`python/src/sverify/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/engine.py).

Found by \#6898.

- Checked 2026-12-31 against ibis-framework 12.0.0, duckdb 2.0.1: the repro above; Ibis's main read, not run


## IB-35: Ibis writes a relation that is used twice as a CTE named `t0`, `t1` and so on, and doesn't check whether …


<span class="lg-dot lg-dot-open">confirmed</span> Ibis 12.0.0 bug


Ibis writes a relation that is used twice as a CTE named `t0`, `t1` and so on, and doesn't check whether the query also reads a database table of that name. The CTE hides the table, so the query returns the CTE's rows. `t.alias(name)` has the same clash with a table called [name](../reference/io.Secret.md#sverify.io.Secret.name). A table read with its schema (`database=`) isn't hidden.

Reproduction:

- ``` python
  import ibis

  con = ibis.duckdb.connect()
  con.raw_sql("CREATE TABLE u AS SELECT unnest([2, 20]) AS k")
  con.raw_sql("CREATE TABLE t2 AS SELECT 80 AS k")
  u = con.table("u")
  r = u.filter(u.k > 1)
  r.union(r).union(con.table("t2")).to_pyarrow()  # [2, 20, 2, 20, 2, 20]; 80 is missing
  ```

How sverify handles it:

- `sverify.engine.refuse_hidden_tables` refuses the clash: when a transform is called over a backend of the caller's, in the checks on the data there, and when a table of [sverify.connect()](../reference/connect.md#sverify.connect) is read through Ibis. [Report.run](../reference/Report.run.md#sverify.Report.run) and [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) don't use Ibis's SQL.

Status: Reproduces on Ibis 12.0.0, the latest release; main names the CTEs the same way. Not reported.

See: issues [\#7005](https://github.com/AlexanderNenninger/sverify/issues/7005); files [`python/src/sverify/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/engine.py), [`python/tests/test_ibis_cte_names.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_ibis_cte_names.py).

Found by the review of \#7004 (2027-01-01).

- Checked 2027-01-01 against ibis-framework 12.0.0, duckdb 2.0.1, ibis main 8de89ca7: Run on the release. On main, read in `ibis/backends/sql/compilers/base.py`: the names still come from a counter. No issue found for it.


# Polars


## PL-1: `%` on floats computes `x - y * floor(x / y)`, so a finite `x % inf` is NaN (`inf * 0`), where Python's …


<span class="lg-dot lg-dot-closed">not a bug</span> Polars 2.1.0 bug


`%` on floats computes `x - y * floor(x / y)`, so a finite `x % inf` is NaN (`inf * 0`), where Python's `%`, which Polars's `%` follows on integers, gives `x` for positive `x` and `inf` for negative `x`. `x % -inf` and `0.0 % inf` are NaN as well.

Reproduction:

- import polars as pl pl.DataFrame({"a": \[5.0, -5.0, 0.0\], "b": \[float("inf")\] \* 3}).select(pl.col("a") % pl.col("b")).to_series().to_list() \# \[nan, nan, nan\]; Python: \[5.0 % inf, -5.0 % inf, 0.0 % inf\] == \[5.0, inf, 0.0\]

How sverify handles it:

- No Polars profile yet; the characterization records it (polars-double-modulus). A writer for the reference's `fmod` would not use `%` for doubles.

Status: Upstream treats it as intended: [pola-rs/polars#30398](https://github.com/pola-rs/polars/issues/30398) was closed as not planned on 2026-11-12, citing the user guide, which promises no exact float results. Unchanged on Polars 2.2.0 (`x % inf` is NaN, `1e20 % 3.0` is 0.0). A narrow report of `x % inf` giving NaN, which is no rounding error, remains possible.

See: facts [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-modulus); upstream <https://github.com/pola-rs/polars/issues/30398>; files [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/probes/probes.json).

Found by the Polars characterization (sverify_dev.probe_polars, `Float64 % Float64`).

- Checked 2026-11-04 against polars 2.1.0: crates/polars-compute/src/arithmetic/float.rs at py-2.1.0, prim_wrapping_mod
- Checked 2026-11-04 against polars 2.1.0, polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: repros/PL-1.py on 2.1.0 (macOS arm64), in-memory and streaming; main source only: crates/polars-compute/src/arithmetic/float.rs. Duplicate search via gh issue list -state all.
- Checked 2026-11-07 against polars 2.1.0: triage: pola-rs/polars searched; \#30398 open
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Unchanged on 2.2.0: `x % inf` is NaN on both engines and `1e20 % 3.0` is 0.0. pola-rs/polars#30398 was closed as not planned on 2026-11-12, the maintainer calling it not a bug and pointing to the user guide's IEEE 754 section.


## PL-2: A `Date` is an `Int32` of days, but chrono's `NaiveDate` covers only about ±262 000 years


<span class="lg-dot lg-dot-closed">duplicate</span> Polars 2.1.0 bug


A `Date` is an `Int32` of days, but chrono's `NaiveDate` covers only about ±262 000 years. A cast of a larger day count to `Date` succeeds, and then casting it to `String`, printing the frame or reading the value panics (`PanicException: out-of-range date`, from `date32_to_date`'s `expect`) where an error or NULL is expected; `dt.year()` of it is NULL.

Reproduction:

- import polars as pl df = pl.DataFrame({"x": \[2\*\*31 - 1\]}, schema={"x": pl.Int32}).select(pl.col("x").cast(pl.Date)) df.select(pl.col("x").dt.year()).item() \# None df.select(pl.col("x").cast(pl.String)) \# PanicException: out-of-range date

How sverify handles it:

- No Polars profile yet; the characterization records it (polars-date-range). The reference's dates stay within 0001-01-01 … 9999-12-31 (#251), so a guarded plan never builds such a date.

Status: Covered by [pola-rs/polars#25742](https://github.com/pola-rs/polars/issues/25742) (open): printing or casting an out-of-range temporal value panics in `temporal_conversions.rs`; this is the same panic for `Date`. Worth a comment there with this case. Reproduces on Polars 2.1.0.

See: facts [polars-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-date-range); issues [\#251](https://github.com/AlexanderNenninger/sverify/issues/251); upstream <https://github.com/pola-rs/polars/issues/25742>, <https://github.com/pola-rs/polars/issues/11991>; files [`engines/polars/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/probes/probes.json).

Found by the Polars characterization (sverify_dev.probe_polars, `date-physical-range`).

- Checked 2026-11-04 against polars 2.1.0: crates/polars-arrow/src/temporal_conversions.rs at py-2.1.0, date32_to_date
- Checked 2026-11-04 against polars 2.1.0, polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: repros/PL-2.py on 2.1.0 (macOS arm64), each step in a subprocess, in-memory and streaming; main source only: crates/polars-arrow/src/temporal_conversions.rs date32_to_date.
- Checked 2026-11-07 against polars 2.1.0: triage: pola-rs/polars searched; \#25742 open
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Still panics with out-of-range date on 2.2.0. pola-rs/polars#25742 is open and discusses Datetime only, so the Date case is worth the comment; fix PRs \#27809 and \#28843 were closed unmerged.


## PL-3: When one side of a float `/`, `//` or `%` has length 1 and the other more (a literal divisor on a frame of …


<span class="lg-dot lg-dot-closed">not a bug</span> Polars 2.1.0 bug


When one side of a float `/`, `//` or `%` has length 1 and the other more (a literal divisor on a frame of two rows or more), Polars computes the reciprocal of the divisor once and multiplies: `x / c` is `x * (1 / c)`, `x // c` is `floor(x * (1 / c))`, `x % c` is `x - c * floor(x * (1 / c))` (`prim_true_div_scalar`, `prim_wrapping_floor_div_scalar`, `prim_wrapping_mod_scalar` in crates/polars-compute/src/arithmetic/float.rs).

So `49.0 / 49.0` is 0.9999999999999999, `49.0 // 49.0` is 0.0 and `49.0 % 49.0` is 49.0, a remainder equal to the divisor. For a subnormal divisor the reciprocal is inf: `0.0 / 1e-310` is NaN and `1e-300 / 1e-310` is inf (IEEE: 0.0 and 10000000000.00003); `%` gives NaN and -inf. `Float32` does the same below about 2.9e-39. On one row, or with two columns, the IEEE kernel runs and gives 1.0, 1.0, 0.0.

Reproduction:

- import polars as pl df = pl.DataFrame({"x": \[49.0, 0.0, 1e-300\]}) df.select(div=pl.col("x") / 49.0, floordiv=pl.col("x") // 49.0, mod=pl.col("x") % 49.0, div_subnormal=pl.col("x") / 1e-310).to_dicts() \# \[{'div': 0.9999999999999999, 'floordiv': 0.0, 'mod': 49.0, 'div_subnormal': inf}, \# {'div': 0.0, 'floordiv': 0.0, 'mod': 0.0, 'div_subnormal': nan}, \# {'div': 2.0408163265306122e-302, 'floordiv': 0.0, 'mod': 1e-300, 'div_subnormal': inf}\] df.head(1).select(div=pl.col("x") / 49.0, floordiv=pl.col("x") // 49.0, mod=pl.col("x") % 49.0).to_dicts() \# \[{'div': 1.0, 'floordiv': 1.0, 'mod': 0.0}\]
- `pl.LazyFrame({"x": [49.0, 0.0, 1e-300] * 2000})` with the same select and `collect(engine="streaming")` gives the same rows as the 3-row frame. The full script is `repros/PL-3.py` in the reports folder.

How sverify handles it:

- sverify gives the divisor of `/` the dividend's length, so that Polars takes the kernel that divides (polars-exact-division, \#5996). `%` and `//` of doubles by a constant are refused.

Status: not a bug upstream: filed [pola-rs/polars#30594](https://github.com/pola-rs/polars/issues/30594), closed as not planned on 2026-11-05 ("Like the linked issues, not a bug"). Polars computes a scalar divisor's reciprocal on purpose; sverify records it in the facts below. The docs that promise IEEE division are PL-8.

See: facts [polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-scalar-divisor), [polars-exact-division](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exact-division), [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-divide), [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-modulus), [polars-fp-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-fp-ieee); upstream <https://github.com/pola-rs/polars/issues/30594>, <https://github.com/pola-rs/polars/issues/23741>, <https://github.com/pola-rs/polars/issues/14596>, <https://github.com/pola-rs/polars/issues/30398>; files [`engines/polars/facts/polars-double-scalar-divisor.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json), [`engines/polars/facts/polars-double-divide.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [`engines/polars/facts/polars-double-modulus.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json), [`engines/polars/facts/polars-fp-ieee.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-fp-ieee.json).

Found by characterizing Polars against the formalization (engines/polars/facts, round 2 source reading of the arithmetic kernels, then a manual repro).

- Checked 2026-11-04 against polars 2.1.0: repro in-memory and streaming, macOS arm64; crates/polars-compute/src/arithmetic/float.rs at py-2.1.0
- Checked 2026-11-04 against polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: source only: float.rs's scalar kernels unchanged (last change \#29356, a rename); no build. Duplicate search (gh issue list -search, gh search issues: modulo, reciprocal, subnormal, denormal, floordiv, division nan) found \#23741, \#14596, \#30398, none on subnormal divisors or a remainder equal to the divisor.
- Checked 2026-11-04 against polars 2.1.0, polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: repros/PL-3.py on 2.1.0 (macOS arm64), in-memory and streaming with POLARS_MAX_THREADS=1; main source only: float.rs scalar kernels.
- Checked 2026-11-04 against polars 2.1.0: the report's example with POLARS_VERBOSE=1 and pl.show_versions() on macOS arm64, Python 3.13.14, before filing
- Checked 2026-11-07 against polars 2.1.0: triage: issue state read


## PL-4: `Expr.log()` on `Float32` computes `f32::log(x, base)` with the default base `math.e` cast to `Float32`, …


<span class="lg-dot lg-dot-closed">not a bug</span> Polars 2.1.0 bug


`Expr.log()` on `Float32` computes `f32::log(x, base)` with the default base `math.e` cast to `Float32`, that is `ln(x) / ln(2.7182817)`, and `ln(2.7182817)` is 0.99999994 in single precision. So the natural logarithm of a `Float32` misses the correctly rounded value by an ulp for many inputs (`log(0.5)` is -0.69314724, numpy's `log` gives -0.6931472). `log10()` is `log(10.0)`, two roundings, also an ulp off (`log10(0.5)`). `Float64` is not affected for the natural log, since `ln(math.e)` rounds to 1.0.

Reproduction:

- import polars as pl s = pl.Series("x", \[0.5, 2.0, 10.0\], dtype=pl.Float32) s.log().to_list() \# \[-0.6931472420692444, 0.6931472420692444, 2.3025853633880615\] s.log10().to_list() \# \[-0.3010299801826477, 0.3010299801826477, 1.0\] \# numpy float32: log \[-0.6931471824645996, 0.6931471824645996, 2.3025851249694824\], log10 \[-0.3010300099849701, 0.3010300099849701, 1.0\]

How sverify handles it:

- sverify does not work around it. `fp32` arithmetic is refused in every profile until \#417's stage 3; a Polars profile that takes `fp32` must widen `fp.log` rounding or shim the natural log.

Status: not a bug by Polars's own terms: the user guide gives no error bound for floating point unless stated ([data types, floating point](https://docs.pola.rs/user-guide/concepts/data-types/overview/#floating-point)), and a maintainer quoted that to close [\#14596](https://github.com/pola-rs/polars/issues/14596). The fact `polars-log-base` records it. A feature request remains possible: `log` with base e, 2 or 10 could call `ln`, `log2` or `log10`. Reproduces on Polars 2.1.0.

See: facts [polars-log-base](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-log-base); issues [\#417](https://github.com/AlexanderNenninger/sverify/issues/417); upstream <https://github.com/pola-rs/polars/issues/23741>; files [`engines/polars/facts/polars-log-base.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-log-base.json).

Found by characterizing Polars against the formalization (engines/polars/facts, round 2 source reading of `LogSeries::log`, then a manual repro).

- Checked 2026-11-04 against polars 2.1.0, numpy 2.5.4: repro on macOS arm64; crates/polars-ops/src/series/ops/log.rs at py-2.1.0
- Checked 2026-11-04 against polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: source only: log.rs and Expr.log unchanged. Duplicate search (float32 log, log precision, natural log float32, log ulp, log base e) found nothing matching.
- Checked 2026-11-04 against polars 2.1.0, numpy 2.5.4, polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: repros/PL-4.py on 2.1.0 (macOS arm64); main source only: crates/polars-ops/src/series/ops/log.rs, py-polars/src/polars/expr/expr.py.
- Checked 2026-11-07 against polars 2.1.0: triage: classified


## PL-5: `pl.cov` and `pl.corr` of `Decimal` columns raise `InvalidOperationError` on the streaming engine and …


<span class="lg-dot lg-dot-closed">duplicate</span> Polars 2.1.0 bug


`pl.cov` and `pl.corr` of `Decimal` columns raise `InvalidOperationError` on the streaming engine and succeed on the in-memory engine. The streaming reductions (`new_cov_reduction`, `new_pearson_corr_reduction`) require a primitive numeric type, which a decimal is not, while the in-memory path casts decimals to `Float64`. The planner types the result as `Float64` for any numeric input, so the plan resolves and the query fails only at execution.

Reproduction:

- import polars as pl from decimal import Decimal as D lf = pl.LazyFrame( {"a": \[D("1.10"), D("2.20"), D("3.35")\], "b": \[D("1.00"), D("2.00"), D("4.00")\]}, schema={"a": pl.Decimal(10, 2), "b": pl.Decimal(10, 2)}, ) lf.select(pl.cov("a", "b")).collect(engine="in-memory").item() \# 1.6916666666666667 lf.select(pl.corr("a", "b")).collect(engine="in-memory").item() \# 0.9843241382880894 lf.select(pl.cov("a", "b")).collect(engine="streaming") \# InvalidOperationError: `cov` operation not supported for dtype `decimal[10,2]` lf.select(pl.corr("a", "b")).collect(engine="streaming") \# InvalidOperationError: `corr` operation not supported for dtype `decimal[10,2]`

How sverify handles it:

- sverify doesn't work around it yet. The workaround is to cast both inputs to `Float64` before `cov` or `corr`, which is what the in-memory engine does and gives the same result.

Status: Covered by [pola-rs/polars#30759](https://github.com/pola-rs/polars/issues/30759) (open, filed 2026-11-13): the same repro and cause, the dtype check in `cov.rs`; no fix PR yet. Reproduces on Polars 2.2.0 with `engine="streaming"`.

See: facts [polars-cov](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-cov), [polars-corr](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-corr); upstream <https://github.com/pola-rs/polars/issues/30759>; files [`engines/polars/facts/polars-cov.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-cov.json), [`engines/polars/facts/polars-corr.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr.json).

Found by the Polars characterization round 2 (source reading of crates/polars-expr/src/reduce/cov.rs, then a manual repro).

- Checked 2026-11-04 against polars 2.1.0: crates/polars-expr/src/reduce/cov.rs at py-2.1.0 (L23-L30, L171-L178: `is_primitive_numeric` checks); crates/polars-expr/src/dispatch/misc.rs L967-L1040 (in memory: other types cast to Float64). Duplicate search: `gh search issues --repo pola-rs/polars` for "cov decimal", "corr decimal", "cov decimal streaming", "cov streaming", "corr streaming", "pearson_corr decimal", "cov operation not supported for dtype decimal" and "operation not supported for dtype decimal" found no matching issue (the last returned other closed Decimal issues: \#26721 product, \#24715 sign, \#29435 floor division).
- Checked 2026-11-04 against polars 2.1.0, polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: repros/PL-5.py on 2.1.0 (macOS arm64), both engines; main source only: crates/polars-expr/src/reduce/cov.rs, reduce/convert.rs.
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0, both engines: the repro gives the same as on 2.1.0; streaming `cov` and `corr` of `Decimal` columns still raise.
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Reproduces on 2.2.0; main unchanged. Covered by pola-rs/polars#30759 (open, filed 2026-11-13): the same repro and cause (`is_primitive_numeric` in `cov.rs`), no fix PR yet.


## PL-6: Common-subexpression elimination hoists a fallible expression that two `when/then` branches share (a …


<span class="lg-dot lg-dot-closed">duplicate</span> Polars 2.1.0 bug


Common-subexpression elimination hoists a fallible expression that two `when/then` branches share (a strict cast) into a `WITH_COLUMNS` evaluated on every row, so the cast raises on the rows the branches' conditions exclude. Without CSE, `when/then` masks the branch and the query succeeds; an eager `DataFrame.select` (no CSE) succeeds too. The same query raises or not depending on an optimization.

Reproduction:

- import polars as pl lf = pl.LazyFrame({"x": \["1", "a"\]}) q = lf.select( pl.when(pl.col("x") == "1").then(pl.col("x").cast(pl.Int64) + 1).alias("a"), pl.when(pl.col("x") == "1").then(pl.col("x").cast(pl.Int64) + 2).alias("b"), ) q.collect() \# InvalidOperationError: conversion from `str` to `i64` failed in column 'x' for 1 out of 2 values: \["a"\] q.collect(engine="streaming") \# the same error q.collect(optimizations=pl.QueryOptFlags(comm_subexpr_elim=False)).rows() \# \[(2, 3), (None, None)\] print(q.explain()) \# SELECT \[when(col("\_\_POLARS_CSER\_…3")).then(col("\_\_POLARS_CSER\_…4") + 1)…\] \# WITH_COLUMNS: \[(col("x") == "1").alias("\_\_POLARS_CSER\_…3"), col("x").strict_cast(Int64).alias("\_\_POLARS_CSER\_…4")\]

How sverify handles it:

- sverify doesn't work around it yet. Its Polars route collects lazily with CSE on, so a plan Lean proves error-free (a CASE guarding a cast, used in two columns) can raise. The workaround is to collect with `optimizations=pl.QueryOptFlags(comm_subexpr_elim=False)`, or to keep fallible expressions out of CSE (Polars could treat strict casts as it does in predicate pushdown's fallible list).

Status: Covered by [pola-rs/polars#30746](https://github.com/pola-rs/polars/issues/30746) (open, filed 2026-11-12): CSE hoists fallible expressions out of a guarded `when/then`; no fix PR yet. Reproduces on Polars 2.2.0, both engines, with CSE on.

See: facts [polars-exec-cse-hoist](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exec-cse-hoist), [polars-exec-when-eager](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exec-when-eager); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444), [\#604](https://github.com/AlexanderNenninger/sverify/issues/604); upstream <https://github.com/pola-rs/polars/issues/30746>; files [`engines/polars/facts/polars-exec-cse-hoist.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-cse-hoist.json), [`engines/polars/probes/probes-streaming.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/probes/probes-streaming.json), [`python/tools/sverify_dev/probe_polars.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/probe_polars.py).

Found by the Polars characterization round 4 (streaming probes, `sverify_dev.probe_polars --diff`, construct s-when-cse-lazy), after round 2's source reading of crates/polars-plan/src/plans/optimizer/cse/csee.rs.

- Checked 2026-11-04 against polars 2.1.0: Probe s-when-cse-lazy in engines/polars/probes/probes-streaming.json: raises with CSE on both engines, \[(2, 3), (None, None)\] without. Duplicate search (`gh issue list --repo pola-rs/polars --state all --search`) for "CSE when then", "subexpression when then", "when then otherwise cse", "strict cast when then raise" and "cse error branch": no matching issue (related: \#30252 when/then PanicException, closed; \#20305 CSE in group_by, open).
- Checked 2026-11-04 against polars 2.1.0, polars main 35a2cb73fdf81d89b2117bec152c3530eb3e4146: repros/PL-6.py on 2.1.0 (macOS arm64), both engines, CSE on and off, plus eager; main source only: crates/polars-plan/src/plans/optimizer/cse/csee.rs.
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the same as on 2.1.0; CSE still hoists the strict cast and the query raises on both engines.
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Reproduces on 2.2.0, both engines. Covered by pola-rs/polars#30746 (open, filed 2026-11-12): CSE hoists fallible expressions (a strict cast, `list.get`) out of `when/then`; no fix PR. \#31178 (SQL `CASE` with a constant cast) is related.


## PL-7: Predicate pushdown merges a later filter into an earlier one unless the later predicate is fallible, and …


<span class="lg-dot lg-dot-settled">fixed upstream</span> Polars 2.1.0 bug fixed in 2.2.0


Predicate pushdown merges a later filter into an earlier one unless the later predicate is fallible, and the fallible list (`is_fallible_top_level`, crates/polars-plan/src/plans/aexpr/mod.rs) holds strict casts, `list.get`/`arr.get` without `null_on_oob`, `replace_strict`, decimal and truncating arithmetic and strict `strptime`. `str.to_integer(strict=True)` raises on text that is not an integer, and it is missing from the list.

So `filter(s != 'x').filter(s.str.to_integer() == 1)` becomes one `FILTER (s != 'x') & (s.str.to_integer() == 1)`. `&` evaluates both sides on every row, so the parse runs on the row the first filter removes and raises. With predicate pushdown off, the query returns the row. Other raising parsers outside the list (`str.to_decimal`, `str.json_decode`, strict temporal parsers other than `strptime`) are the same class; not probed.

Reproduction:

- import polars as pl lf = pl.LazyFrame({"s": \["1", "x"\]}) q = lf.filter(pl.col("s") != "x").filter(pl.col("s").str.to_integer() == 1) q.collect() \# ComputeError: strict integer parsing failed for 1 value(s): \["x"\] q.collect(engine="streaming") \# the same error q.collect(optimizations=pl.QueryOptFlags(predicate_pushdown=False)).rows() \# \[('1',)\] print(q.explain()) \# FILTER (col("s") != "x") & (col("s").str.to_integer(\[dyn int: 10\]) == 1)

How sverify handles it:

- sverify collects every translated plan with `predicate_pushdown=False` (`sverify_polars.engine`), so its plans keep their filter order. The fix upstream is to add `str.to_integer(strict=True)` and the other raising string parsers to `is_fallible_top_level`.

Status: Reproduces on Polars 2.1.0, the latest release; `is_fallible_top_level` was unchanged on main on 2026-11-04 (35a2cb73). No upstream issue: [\#22284](https://github.com/pola-rs/polars/issues/22284) fixed the class for strict casts, and [\#28521](https://github.com/pola-rs/polars/issues/28521) (open) is a strict `strptime` pushed into a Parquet scan.

See: facts [polars-exec-predicate-pushdown](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exec-predicate-pushdown); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/pola-rs/polars/issues/22284>, <https://github.com/pola-rs/polars/issues/28521>; files [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/engine.py), [`engines/polars/facts/polars-exec-predicate-pushdown.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-predicate-pushdown.json).

Found by the Polars characterization reverse pass (2026-11-04): each open fact checked against the source, docstrings and user guide at py-2.1.0 and Polars's own tests, with light probes on both engines; the source reading of predicate pushdown for polars-exec-predicate-pushdown, then a manual repro.

- Checked 2026-11-04 against polars 2.1.0: Repro on both engines, with and without predicate pushdown (Polars 2.1.0, macOS arm64, POLARS_IDEAL_MORSEL_SIZE=64). Source at py-2.1.0: crates/polars-plan/src/plans/aexpr/mod.rs#L294-L355 (the fallible list), crates/polars-plan/src/plans/aexpr/function_expr/strings.rs#L49-L50 and \#L262-L263 (`ToInteger`, a plain elementwise function), crates/polars-plan/src/plans/optimizer/predicate_pushdown/mod.rs#L266-L300 (a filter's predicate is pushed into the filter below). Main at 35a2cb73 (2026-11-04, `gh api repos/pola-rs/polars/contents/crates/polars-plan/src/plans/aexpr/mod.rs?ref=main`): `is_fallible_top_level` at L298-L360 has the same arms, with no `ToInteger`. Duplicate search (`gh issue list --repo pola-rs/polars --state all --search`) for "to_integer predicate pushdown", "str.to_integer filter", "predicate pushdown strict parsing failed", "strict integer parsing failed filter", "fallible predicate pushdown", "is_fallible", "predicate pushdown raises filtered rows", "to_integer strict filter error", "filter pushdown cast error rows removed", "str.to_decimal filter" and "predicate pushdown error string parse": no matching issue. Related: \#22284 (closed: strict casts pushed down, the fix that added the list), \#28521 (open: a fallible `strptime` pushed into `scan_parquet`).
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: fixed. `str.to_integer(strict=True)` is no longer merged into the filter before it (explain(): FILTER (col("s").str.to_integer(…) == 1) FROM FILTER col("s") != "x"), and the query returns \[('1',)\] on both engines with predicate pushdown on.


## PL-8: The documentation says float division follows IEEE 754, and division by a literal or one-row divisor does not


<span class="lg-dot lg-dot-open">confirmed</span> Polars 2.1.0 bug


The documentation says float division follows IEEE 754, and division by a literal or one-row divisor does not. Pages: `Expr.truediv` (https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.truediv.html, py-polars/src/polars/expr/expr.py#L6928-L6933 at py-2.1.0), Notes: "Zero-division behaviour follows IEEE-754", with 0/0 NaN and n/0 ±infinity; and the user guide (https://docs.pola.rs/user-guide/concepts/data-types-and-structures/#floating-point-numbers, docs/source/user-guide/concepts/data-types-and-structures.md#L176-L190): Polars "generally follows the IEEE 754 floating point standard", with NaN ordering and the sign of zero or NaN as the listed exceptions.

With a length-1 divisor, `/`, `//` and `%` multiply by the reciprocal (crates/polars-compute/src/arithmetic/float.rs#L78-L119, PL-3). A nonzero finite divisor then creates NaN and infinity: `0.0 / 1e-310` is NaN (IEEE 0.0), `1e-300 / 1e-310` is inf (IEEE 1e10), and `49.0 % 49.0` is 49.0, outside `[0, |y|)`. The user guide's accuracy paragraph ("does not provide guarantees on the error") covers the ulp in `49.0 / 49.0 = 0.9999999999999999`; it does not cover a NaN from two finite nonzero operands. Integer `/` casts to `Float64` first, so it takes the reciprocal too.

Secondary: the `floordiv` docstring (expr.py#L6702-L6745) says Polars "first does the floating-point division … and then performs the flooring". With a literal divisor that is `floor(x * (1 / c))`: `pl.col("x") // 49.0` on `x = 49.0` is 0.0 on a frame of two rows or more.

Reproduction:

- import polars as pl pl.DataFrame({"x": \[49.0, 0.0, 1e-300\]}).select( pl.col("x") / 1e-310, (pl.col("x") // 49.0).alias("fd"), (pl.col("x") % 49.0).alias("m") ).to_dict(as_series=False) \# {'x': \[inf, nan, inf\], 'fd': \[0.0, 0.0, 0.0\], 'm': \[49.0, 0.0, 1e-300\]} pl.DataFrame({"a": \[49, 5\]}).select(pl.col("a") / 49, pl.col("a") / 3) \# 49 / 49 = 0.9999999999999999, 5 / 3 = 1.6666666666666665
- On the streaming engine, a frame shorter than the thread count streams as one-row morsels and gives the IEEE values, so which result a row gets depends on the morsel length (polars-double-scalar-divisor).

How sverify handles it:

- Nothing to work around: sverify follows the engine's behaviour, which the facts record. The fix is in Polars's documentation. Suggested fix: list the reciprocal for a scalar divisor among the user guide's exceptions, with the subnormal case, or drop the reciprocal for divisors whose reciprocal overflows.

Status: A bug in the documentation. The engine's behaviour (PL-3) was closed as intended on 2026-11-05 ([\#30594](https://github.com/pola-rs/polars/issues/30594)), so the `truediv` Notes and the user guide's IEEE 754 claim are what is wrong. Unchanged on main (35a2cb73, 2026-11-04). No docs issue found.

See: facts [polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-scalar-divisor), [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-divide), [polars-int-true-divide](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-int-true-divide); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/pola-rs/polars/issues/23741>, <https://github.com/pola-rs/polars/issues/14596>, <https://github.com/pola-rs/polars/issues/30398>, <https://github.com/pola-rs/polars/issues/30594>; files [`engines/polars/facts/polars-double-scalar-divisor.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json), [`engines/polars/facts/polars-double-divide.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [`engines/polars/facts/polars-int-true-divide.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-true-divide.json).

Found by the Polars characterization reverse pass (2026-11-04): the docstrings and user guide at py-2.1.0 checked against each open fact.

- Checked 2026-11-04 against polars 2.1.0: Repro on Polars 2.1.0 (macOS arm64). Main at 35a2cb73: expr.py#L6931 still reads "Zero-division behaviour follows IEEE-754", the user guide's IEEE paragraph is at data-types-and-structures.md#L178, and `floordiv` still says Polars "first does the floating-point division" (expr.py#L6715). Duplicate search for "truediv reciprocal", "division scalar reciprocal precision", "division by literal not IEEE" and "x / 49.0 0.9999999999999999": no docs issue.
- Checked 2026-11-07 against polars 2.1.0: triage: pola-rs/polars searched; \#30594's state read
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the `truediv` and `__truediv__` docstrings are the same as at 2.1.0.
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Reproduces on 2.2.0; the wording is unchanged on main (`expr.py` L6749 and L6965, the user guide L178). Division by an exact zero follows IEEE; the wrong results come from subnormal divisors (`0/5e-324` is NaN, `1e-300/5e-324` is inf). \#30398 was closed citing the guide's "generally follows IEEE 754", so lead with those, not the 1-ulp error.


## PL-9: The documentation of `Expr.round` …


<span class="lg-dot lg-dot-open">confirmed</span> Polars 2.1.0 bug


The documentation of `Expr.round` (https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.round.html, py-polars/src/polars/expr/expr.py#L2001-L2025 at py-2.1.0) says strategies starting with `half_` "round all values to the *nearest* rounded value, only using the strategy to break ties when a value falls exactly between two rounded values".

`round(d)` rounds `x * 10^d`, itself rounded, and divides back (crates/polars-ops/src/series/ops/round.rs#L100-L136), so a double just below a decimal tie can round up. The double 2.675 is 2.67499999999999982236…, nearer 2.67, and Polars gives 2.68 in both `half_` modes; 1835.665 (1835.66499999999996362…) gives 1835.67 with `half_away_from_zero`. Polars's own `test_round` (py-polars/tests/unit/lazyframe/test_lazyframe.py#L564) expects 1835.67 for the default mode, gets 1835.66, and passes only on its `rel_tol` of 1e-5.

Reproduction:

- import polars as pl pl.Series(\[2.675, 1835.665\]).round(2).to_list() \# \[2.68, 1835.66\] pl.Series(\[2.675, 1835.665\]).round(2, mode="half_away_from_zero").to_list() \# \[2.68, 1835.67\] \# 2.675 is 2.67499999999999982236…, 1835.665 is 1835.66499999999996362…: \# neither is a tie, the nearest values are 2.67 and 1835.66 (Python's round gives both).

How sverify handles it:

- Nothing to work around: sverify follows the engine's behaviour, which the facts record. The fix is in Polars's documentation. Suggested fix: say that a decimal text's ties may round either way (as Python's `round` docs warn), or round the exact value in the kernel.

Status: A bug in the documentation, or in `round`: the docs and the kernel disagree. Reproduces on Polars 2.1.0 (2.675 rounds to 2.68 in both `half_` modes); the docstring was unchanged on main on 2026-11-04. No upstream issue found.

See: facts [polars-round-digits](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-round-digits), [polars-ulp-round](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-ulp-round); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/pola-rs/polars/issues/12812>; files [`engines/polars/facts/polars-round-digits.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round-digits.json), [`engines/polars/facts/polars-ulp-round.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-round.json).

Found by the Polars characterization reverse pass (2026-11-04): the docstrings and user guide at py-2.1.0 checked against each open fact.

- Checked 2026-11-04 against polars 2.1.0: Probe on both engines (POLARS_IDEAL_MORSEL_SIZE=64): `round(2)` of \[2.675, 1835.665, 0.285, 1.005\] is \[2.68, 1835.66, 0.28, 1.0\], with `half_away_from_zero` \[2.68, 1835.67, 0.28, 1.0\]. Main at 35a2cb73: the wording is at expr.py#L2016-L2017. Duplicate search for "round nearest docs 2.675", "round half_to_even 2.675" and "round decimals incorrect": no matching issue.
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the `round` docstring is the same as at 2.1.0.
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Reproduces on 2.2.0 (2.675 rounds to 2.68); `expr.py` L2018 on main still says nearest. No issue found.


## PL-10: The documentation of `Expr.nan_min` and `Series.nan_min` …


<span class="lg-dot lg-dot-open">confirmed</span> Polars 2.1.0 bug


The documentation of `Expr.nan_min` and `Series.nan_min` (https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.nan_min.html, py-polars/src/polars/expr/expr.py#L3751 and py-polars/src/polars/series/series.py#L2316 at py-2.1.0) says "This differs from numpy's `nanmax` as numpy defaults to propagating NaN values, whereas polars defaults to ignoring them." It should name `nanmin`. In both `nan_max` and `nan_min` the reason describes numpy's `max`/`min`, which propagate NaN, while numpy's `nanmax`/`nanmin` ignore NaN, the opposite of what the sentence attributes to them.

Reproduction:

- Text only. py-polars/src/polars/expr/expr.py at py-2.1.0, `nan_min`: "This differs from numpy's `nanmax` as numpy defaults to propagating NaN values, whereas polars defaults to ignoring them." numpy: `np.nanmin([1.0, np.nan])` is 1.0 and `np.min([1.0, np.nan])` is nan.

How sverify handles it:

- Nothing to work around: sverify follows the engine's behaviour, which the facts record. The fix is in Polars's documentation. Suggested wording: "This matches numpy's `min`, which propagates NaN; Polars's `min` ignores NaN, as numpy's `nanmin` does."

Status: A minor bug in the documentation's text. On main (8dcc6b28, 2026-11-07) `nan_min` names numpy's `nanmin`, so the wrong name is fixed there; the reason in both `nan_max` and `nan_min` still says numpy's `nanmax`/`nanmin` propagate NaN. No upstream issue found.

See: facts [polars-min-max-nan](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-min-max-nan); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/pola-rs/polars/issues/17513>; files [`engines/polars/facts/polars-min-max-nan.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-min-max-nan.json).

Found by the Polars characterization reverse pass (2026-11-04): the docstrings and user guide at py-2.1.0 checked against each open fact.

- Checked 2026-11-04 against polars 2.1.0: Docstrings at py-2.1.0 (expr.py `nan_max` and `nan_min` both say `nanmax`). Main at 35a2cb73: expr.py and series.py say `nanmax` in `nan_max` and `nanmin` in `nan_min`, with the same reason. Duplicate search for "nan_min docstring nanmax": only \#17513 (related).
- Checked 2026-11-07 against polars 2.1.0, polars main 8dcc6b28: triage: docstring read on main
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: partly fixed. `nan_min` now names numpy's `nanmin`, but both docstrings still say numpy's `nanmax`/`nanmin` propagate NaN, which they don't.
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Unchanged on main: `expr.py` L3755 and L3779, `series.py` L2345 and L2364 still give the wrong reason. No issue found.


## PL-11: The documentation of `Expr.quantile` …


<span class="lg-dot lg-dot-open">confirmed</span> Polars 2.1.0 bug


The documentation of `Expr.quantile` (https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.quantile.html, py-polars/src/polars/expr/expr.py#L4813-L4830 at py-2.1.0) says "If a single float, returns a single f64 value per row." and "If a list of floats, returns a list of f64 values per row".

The result type is `moment_dtype` (crates/polars-plan/src/plans/aexpr/function_expr/schema.rs#L689-L704): `Float32` and `Float16` keep their type, `Date` gives `Datetime(us)`, and other numeric types give `Float64`.

Reproduction:

- import polars as pl from datetime import date lf = pl.LazyFrame({"a": pl.Series(\[1.0, 2.0, 3.0, 4.0\], dtype=pl.Float32)}) lf.select(pl.col("a").quantile(0.4, "linear")).collect().schema \# Schema({'a': Float32}) pl.LazyFrame({"d": \[date(2020, 1, 1), date(2020, 1, 2)\]}).select(pl.col("d").quantile(0.5)).collect().schema \# Schema({'d': Datetime(time_unit='us', time_zone=None)})

How sverify handles it:

- Nothing to work around: sverify follows the engine's behaviour, which the facts record. The fix is in Polars's documentation. Suggested wording: "returns one value per row: Float32 for Float32 input, Float64 for other numeric input, and the temporal type for temporal input (Date gives Datetime)".

Status: A bug in the documentation. Reproduces on Polars 2.1.0 ([quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) of `Float32` is `Float32`); the docstring was unchanged on main on 2026-11-04. No upstream issue found.

See: facts [polars-quantile](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-quantile); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); files [`engines/polars/facts/polars-quantile.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-quantile.json).

Found by the Polars characterization reverse pass (2026-11-04): the docstrings and user guide at py-2.1.0 checked against each open fact.

- Checked 2026-11-04 against polars 2.1.0: Probe: `Float32` \[1, 2, 3, 4\] `quantile(0.4, 'linear')` and `median()` are `Float32` on both engines; `Date` `quantile(0.5)` is `Datetime(us)`. Main at 35a2cb73: expr.py#L4829 still says "returns a single f64 value per row". Duplicate search for "quantile Float32 dtype docs" and "quantile returns f64": no matching issue.
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) docstring still says it returns f64; it now adds 'A null quantile gives a null result' (#31027).
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Reproduces on 2.2.0 (a `Float32` input stays `Float32`); the sentence moved to `expr.py` L4856 on main. No issue found.


## PL-12: The documentation of `list.get` …


<span class="lg-dot lg-dot-open">confirmed</span> Polars 2.1.0 bug


The documentation of `list.get` (https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.list.get.html, py-polars/src/polars/expr/list.py#L603-L624 at py-2.1.0) says "So index `0` would return the first item of every sublist and index `-1` would return the last item of every sublist if an index is out of bounds, it will return a `None`." The same sentence is in `Series.list.get` (series/list.py#L434), `Expr.arr.get` (expr/array.py#L822) and `Series.arr.get` (series/array.py#L613).

The same docstring's `null_on_oob` says "False -\> raise an error", and its default is `False`: an out-of-range index raises `ComputeError: get index is out of bounds` (crates/polars-ops/src/chunked_array/list/namespace.rs#L320-L338, whose Rust doc comment at L320-L323 has the same stale sentence). The `arr` variants were not probed; their signature has the same default (expr/array.py#L816).

Reproduction:

- import polars as pl pl.LazyFrame({"l": \[\[1\], \[\]\]}).select(pl.col("l").list.get(0)).collect() \# ComputeError: get index is out of bounds pl.LazyFrame({"l": \[\[1\], \[\]\]}).select(pl.col("l").list.get(0, null_on_oob=True)).collect().rows() \# \[(1,), (None,)\]

How sverify handles it:

- Nothing to work around: sverify follows the engine's behaviour, which the facts record. The fix is in Polars's documentation. Suggested fix: drop the sentence, or say "if an index is out of bounds, it raises, or returns `None` with `null_on_oob=True`".

Status: A bug in the documentation. Reproduces on Polars 2.1.0 (an out-of-range `list.get` raises `ComputeError`); the sentence was unchanged on main on 2026-11-04. No upstream issue found.

See: facts [polars-list-index](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-list-index); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); files [`engines/polars/facts/polars-list-index.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-list-index.json).

Found by the Polars characterization reverse pass (2026-11-04): the docstrings and user guide at py-2.1.0 checked against each open fact.

- Checked 2026-11-04 against polars 2.1.0: Repro on both engines (POLARS_IDEAL_MORSEL_SIZE=64). Main at 35a2cb73: expr/list.py#L616 still says "it will return a `None`". Duplicate search for "list.get out of bounds docs None" and "list.get null_on_oob docstring": no matching issue.
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the `list.get` docstring is the same as at 2.1.0.
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: Reproduces on 2.2.0 (the default raises `ComputeError`); `expr/list.py` L616 on main still says None. No issue found.


## PL-13: The documentation of `pl.when` …


<span class="lg-dot lg-dot-closed">not a bug</span> Polars 2.1.0 bug


The documentation of `pl.when` (https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.when.html, py-polars/src/polars/functions/whenthen.py#L48-L51 and \#L80 at py-2.1.0) says "Polars computes all expressions passed to `when-then-otherwise` in parallel and filters afterwards. This means each expression must be valid on its own" and "Note that `when-then` always executes all expressions."

An elementwise branch is evaluated with its input columns masked to NULL on the rows its condition excludes (crates/polars-expr/src/expressions/ternary.rs#L110-L203), on both engines, so a strict cast in such a branch does not raise there. Polars's own tests pin the masking (py-polars/tests/unit/functions/test_when_then.py#L916-L960). The masking has limits the docs could state: non-elementwise branches, branches under `group_by().agg` or `over`, and a subexpression that common-subexpression elimination hoists out of two branches (PL-6).

Reproduction:

- import polars as pl pl.LazyFrame({"x": \["1", "a"\]}).select( pl.when(pl.col("x") == "1").then(pl.col("x").cast(pl.Int64)) ).collect().rows() \# \[(1,), (None,)\] on both engines; the docs predict an InvalidOperationError

How sverify handles it:

- sverify relies on the masking for elementwise branches (polars-exec-when-eager) and on the facts' limits for the rest. The fix is in Polars's documentation: document the masking and its limits, or state that it is not guaranteed.

Status: not a bug: the docs are stricter than the code, so a reader who follows them is safe, and the masking is pinned by Polars's own tests. The facts below record what the code does. Related: [\#25457](https://github.com/pola-rs/polars/issues/25457) (open) asks to clarify the same paragraph.

See: facts [polars-exec-when-eager](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exec-when-eager), [polars-exec-cse-hoist](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exec-cse-hoist); issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/pola-rs/polars/issues/25457>; files [`engines/polars/facts/polars-exec-when-eager.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-when-eager.json), [`engines/polars/facts/polars-exec-cse-hoist.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-cse-hoist.json).

Found by the Polars characterization reverse pass (2026-11-04): the docstrings and user guide at py-2.1.0 checked against each open fact.

- Checked 2026-11-04 against polars 2.1.0: Repro on both engines (POLARS_IDEAL_MORSEL_SIZE=64). Main at 35a2cb73: whenthen.py#L49 and \#L80 keep the warning. Duplicate search for "when then docs computes all expressions": \#25457 (open, related: an aggregation in a branch computed over all rows).
- Checked 2026-11-07 against polars 2.1.0: triage: classified


## PL-14: On the streaming engine, `group_by` on one plain input column over a frame of one row whose value is NULL …


<span class="lg-dot lg-dot-settled">fixed upstream</span> Polars 2.1.0 bug fixed in 2.2.0


On the streaming engine, `group_by` on one plain input column over a frame of one row whose value is NULL gives `var(ddof=0)` and `std(ddof=0)` 0.0 for that group, where a group with no non-null values should be null, as the in-memory engine and the ungrouped streaming query give. A computed key (`with_columns(k=pl.col("g")).group_by("k")`), two keys, a second NULL row or another group beside it give null. A one-row group whose value is NaN (or ±inf) gives 0.0 the same way, where the in-memory engine and the ungrouped streaming query give NaN (engine fact polars-var-pop-one-nan).

Reproduction:

- import polars as pl lf = pl.LazyFrame({"g": \[0\], "x": \[None\]}, schema={"g": pl.Int64, "x": pl.Float64}) q = lf.group_by("g").agg(pl.col("x").var(ddof=0), pl.col("x").std(ddof=0).alias("s")) print(q.collect(engine="streaming").rows()) \# \[(0, 0.0, 0.0)\] print(q.collect(engine="in-memory").rows()) \# \[(0, None, None)\] lf = pl.LazyFrame({"g": \[1\], "x": \[float("nan")\]}).group_by("g").agg(pl.col("x").var(ddof=0)) print(lf.collect(engine="streaming").rows()) \# \[(1, 0.0)\] print(lf.collect(engine="in-memory").rows()) \# \[(1, nan)\]

How sverify handles it:

- Not reached by sverify: its translation groups by computed key columns (`__sv_g0`, …, `polars_engine`'s aggregate), which give null. Checked through `sverify.verify(...).run(con, "polars")` with a one-row NULL `DOUBLE`, `BIGINT` and `INT` column: NULL, as DuckDB. A translation that grouped by the input column itself would need a count check.

Status: Reproduces on Polars 2.1.0, the latest release, streaming engine only, when the group key is one input column taken as it is. Not checked against main. No upstream issue found (searched streaming var/std of a null group).

See: facts [polars-var-std-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-var-std-streaming), [polars-var-pop-one-nan](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-var-pop-one-nan); issues [\#918](https://github.com/AlexanderNenninger/sverify/issues/918); files [`python/tools/sverify_dev/probe_statistics.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/probe_statistics.py), [`engines/polars/facts/polars-var-std-streaming.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-std-streaming.json).

Found by sverify_dev.probe_statistics (statistics evidence session for \#918 Part B, 2026-11-07): the n0 case, grouped, on the streaming engine.

- Checked 2026-11-07 against polars 2.1.0: Streaming 0.0 with one plain key column; in memory null; computed key, two keys, two NULL rows, or one NULL row beside a group with a value: null; ungrouped null; through sverify null. `var(ddof=1)` is null in every case.
- Checked 2026-11-07 against polars 2.1.0: triage: repro run on 2.1.0; pola-rs/polars searched
- Checked 2026-11-29 against polars 2.1.0: the upstream-bug sweep: a one-row NaN group gives 0.0 streaming, NaN in memory and ungrouped
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: fixed (#30747). Streaming `group_by` of a one-row NULL group gives \[(0, None, None)\] and of a one-row NaN group \[(1, nan)\], as in memory.


## PL-15: With a literal operand, `x + 0.0` and `x - 0.0` return `x`, and `0.0 - x` returns `-x`


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


With a literal operand, `x + 0.0` and `x - 0.0` return `x`, and `0.0 - x` returns `-x`. IEEE 754 gives `+0.0` for `-0.0 + 0.0` and for `0.0 - 0.0`; Polars gives `-0.0`. A one-row morsel on the streaming engine takes the IEEE path, so the sign depends on the engine and the frame's size.

Reproduction:

- ``` python
  import math, polars as pl
  df = pl.DataFrame({'x': [-0.0, 0.0]})
  out = df.lazy().select(a=pl.col('x') + 0.0, s=pl.lit(0.0) - pl.col('x')).collect()
  [[math.copysign(1, v) for v in out[c]] for c in out.columns]
  # [[-1.0, 1.0], [1.0, -1.0]]: IEEE gives +0.0 in both columns
  ```

How sverify handles it:

- The engine facts record it; sverify's Polars profile models the zero sign from them.

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). No upstream issue found (searched signed and negative zero).

See: facts [polars-zero-add](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-zero-add), [polars-zero-sign-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-zero-sign-streaming), [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-double-arith); pull requests [\#2589](https://github.com/AlexanderNenninger/sverify/pull/2589), [\#2722](https://github.com/AlexanderNenninger/sverify/pull/2722).

Found by the upstream-bug sweep of 2026-11-29: engine facts polars-zero-add and polars-zero-sign-streaming (PR \#2722, \#2589).

- Checked 2026-11-29 against polars 2.1.0: in memory: both shortcuts give -0.0; streaming on a three-row frame: +0.0
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the same as on 2.1.0; adding a literal `0.0` still keeps `-0.0`.


## PL-16: The JSON plan format writes a NaN or infinite float literal as `{"Float": null}`, so …


<span class="lg-dot lg-dot-closed">duplicate</span> Polars 2.1.0 bug


The JSON plan format writes a NaN or infinite float literal as `{"Float": null}`, so `LazyFrame.serialize(format="json")` and `Expr.meta.serialize(format="json")` lose the value and deserializing the output fails. The binary format round-trips.

Reproduction:

- ``` python
  import io, polars as pl
  lf = pl.LazyFrame({'x': [1.0]}).select(y=pl.col('x') + pl.lit(float('nan')))
  s = lf.serialize(format='json')          # … {"Float":null} …
  pl.LazyFrame.deserialize(io.StringIO(s), format='json')
  # ComputeError: invalid type: null, expected f64
  ```

How sverify handles it:

- The Polars test replay skips the cases with such literals (`polars_tests.py`).

Status: Reproduces on Polars 2.1.0. pola-rs/polars#25491 (open) reports it; JSON serialization of a LazyFrame is deprecated.

See: upstream <https://github.com/pola-rs/polars/issues/25491>; pull requests [\#2645](https://github.com/AlexanderNenninger/sverify/pull/2645); files [`python/tools/sverify_dev/polars_tests.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/polars_tests.py).

Found by the upstream-bug sweep of 2026-11-29: PR \#2645 (the Polars test replay).

- Checked 2026-11-29 against polars 2.1.0: NaN and inf literals, LazyFrame and Expr; binary round trip works
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: pola-rs/polars#25491 is open with the same NaN literal; \#29465 (open) covers NaN and inf literals in Expr JSON, and fix PR \#29616 was closed (NaN and inf are not JSON). Nothing new to comment.


## PL-17: A literal exponent of 0.5 is computed as `sqrt`


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


A literal exponent of 0.5 is computed as `sqrt`. IEEE `pow` gives `+inf` for `(-inf) ** 0.5` and `+0.0` for `(-0.0) ** 0.5`; `sqrt` gives NaN and `-0.0`. In memory a column exponent of 0.5 gives the IEEE values, so the result depends on whether the exponent is a literal; the streaming engine gives the `sqrt` values for both.

Reproduction:

- ``` python
  import polars as pl
  df = pl.DataFrame({'x': [float('-inf'), -0.0], 'e': [0.5, 0.5]})
  df.select(lit=pl.col('x') ** 0.5, col=pl.col('x') ** pl.col('e'))
  # lit: [nan, -0.0]   col: [inf, 0.0]   (Python: math.pow(-inf, 0.5) = inf)
  ```

How sverify handles it:

- The engine facts record it; sverify's Polars profile models it.

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). No upstream issue found.

See: facts [polars-exec-platform](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-exec-platform), [polars-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-elem-rounding).

Found by the upstream-bug sweep of 2026-11-29: engine facts polars-exec-platform and polars-elem-rounding.

- Checked 2026-11-29 against polars 2.1.0: in memory and streaming
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the same as on 2.1.0; a literal exponent 0.5 is still `sqrt`.


## PL-18: A comparison of `Datetime("ms")` with `Datetime("us")` casts both sides to the coarser unit, so 1.5 s …


<span class="lg-dot lg-dot-closed">duplicate</span> Polars 2.1.0 bug


A comparison of `Datetime("ms")` with `Datetime("us")` casts both sides to the coarser unit, so 1.5 s equals 1.5005 s. DuckDB compares in the finer unit: `=` false, `<` true.

Reproduction:

- ``` python
  import polars as pl
  df = pl.DataFrame({'ms': [1500], 'us': [1_500_500]}).select(
      ms=pl.col('ms').cast(pl.Datetime('ms')), us=pl.col('us').cast(pl.Datetime('us')))
  df.select(eq=pl.col('ms') == pl.col('us'), lt=pl.col('ms') < pl.col('us'))
  # eq True, lt False
  ```

How sverify handles it:

- The engine fact records it; sverify's Polars translation casts to the finer unit first.

Status: Reproduces on Polars 2.1.0. pola-rs/polars#22435 (open, "Supertyping of TimeUnit is lossy") covers it.

See: facts [polars-ts-units-compare-coarse](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-ts-units-compare-coarse); upstream <https://github.com/pola-rs/polars/issues/22435>.

Found by the upstream-bug sweep of 2026-11-29: engine fact polars-ts-units-compare-coarse.

- Checked 2026-11-29 against polars 2.1.0: the repro above
- Checked 2026-11-30 against polars 2.2.0, polars main 3894d7fa: pola-rs/polars#22435 is open (moved to 3.0); \#27726 (open) already shows the column-to-column case. A comment adds little unless it leads with equality being true for two different instants.


## PL-19: Reading an Arrow `timestamp[s]` holding 2^62 gives a `Datetime("ms")`, and a cast of it to …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


Reading an Arrow `timestamp[s]` holding 2^62 gives a `Datetime("ms")`, and a cast of it to `Datetime("us")` gives the physical value 0: the count is multiplied by 1000 with no check and wraps. Casting a `Datetime("ms")` of 2^62 to `Datetime("us")` in an expression panics instead (`PanicException: invalid or out-of-range datetime`). DuckDB raises a Conversion Error.

Reproduction:

- ``` python
  import polars as pl, pyarrow as pa
  df = pl.from_arrow(pa.table({'v': pa.array([2**62], pa.timestamp('s'))}))  # Datetime('ms')
  df.select(pl.col('v').cast(pl.Datetime('us')).to_physical()).item()   # 0
  pl.DataFrame({'v': [2**62]}).select(pl.col('v').cast(pl.Datetime('ms')).cast(pl.Datetime('us')))
  # PanicException: invalid or out-of-range datetime
  ```

How sverify handles it:

- sverify's Polars scans check the range before widening (the engine fact).

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). No upstream issue found; pola-rs/polars#31066 (open) handles other time-unit edge cases at ingest.

See: facts [polars-ts-widen-wraps](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-ts-widen-wraps).

Found by the upstream-bug sweep of 2026-11-29: engine fact polars-ts-widen-wraps.

- Checked 2026-11-29 against polars 2.1.0, pyarrow 26.0.1: both forms of the repro
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: partly fixed. Casting `datetime[ms]` 2\*\*62 to `datetime[us]` now raises `InvalidOperationError` (conversion failed) instead of panicking; the scan from Arrow `timestamp('s')` widened to `us` still gives 0 (wraps).


## PL-20: `LazyFrame.show_graph(engine="streaming", plan_stage="physical", raw_output=True)` raises a …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


`LazyFrame.show_graph(engine="streaming", plan_stage="physical", raw_output=True)` raises a `PanicException` ("Formatting argument out of range") when an expression's text is longer than 65,535 characters (polars-stream's `fmt.rs`).

Reproduction:

- ``` python
  import polars as pl
  lf = pl.LazyFrame({'x': [1]}).select(y=pl.lit('a' * 70000) + pl.col('x').cast(pl.String))
  lf.show_graph(engine='streaming', plan_stage='physical', raw_output=True)
  # PanicException: Formatting argument out of range
  ```

How sverify handles it:

- sverify's Polars engine catches the panic and reports the plan as uninspectable.

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). Not reported upstream; pola-rs/polars#31173 (open) is the same formatter limit in `str.zfill`.

See: files [`engines/polars/src/sverify_polars/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/engine.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in engines/polars/src/sverify_polars/engine.py.

- Checked 2026-11-29 against polars 2.1.0: the repro above


## PL-21: An expression's struct cast pairs fields by name: `{a, b}` cast to `Struct(b: Int64, a: Int64)` works


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


An expression's struct cast pairs fields by name: `{a, b}` cast to `Struct(b: Int64, a: Int64)` works. When the reordered target also narrows a field, the cast raises `structs field name mismatch: a vs b`, though every value fits; the same narrowing in the source's order works.

Reproduction:

- ``` python
  import polars as pl
  s = pl.DataFrame({'s': [{'a': 1, 'b': 2}]})
  s.select(pl.col('s').cast(pl.Struct({'b': pl.Int64, 'a': pl.Int64})))   # ok
  s.select(pl.col('s').cast(pl.Struct({'a': pl.Int32, 'b': pl.Int32})))   # ok
  s.select(pl.col('s').cast(pl.Struct({'b': pl.Int32, 'a': pl.Int32})))
  # InvalidOperationError: … structs field name mismatch: a vs b
  ```

How sverify handles it:

- The engine fact records it; sverify refuses direct struct casts.

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). pola-rs/polars#30471 (closed 2026-11-03, after 2.1.0) is about strict struct casts accepting reordered fields; this one refuses a reorder that narrows. Not checked whether 2.2.0 changed it.

See: facts [polars-struct-cast-by-name](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-struct-cast-by-name).

Found by the upstream-bug sweep of 2026-11-29: engine fact polars-struct-cast-by-name.

- Checked 2026-11-29 against polars 2.1.0: the repro above
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: changed, not fixed (#30538). Struct casts now pair fields by position and need the same names in the same order: every reordered target raises 'structs field name mismatch', the Int64 reorder that worked on 2.1.0 included (polars-struct-cast-by-name-2).


## PL-22: `var(ddof=0)` of two equal values near the top of the double range is NaN, ungrouped and grouped, where …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


`var(ddof=0)` of two equal values near the top of the double range is NaN, ungrouped and grouped, where the variance is exactly 0; an intermediate overflows. DuckDB's `var_pop` of the same values is 0.0.

Reproduction:

- ``` python
  import polars as pl
  v = pl.DataFrame({'x': [1e308, 1e308]})
  v.select(pl.col('x').var(ddof=0)).item()                                   # nan
  v.with_columns(g=pl.lit(1)).group_by('g').agg(pl.col('x').var(ddof=0))   # nan
  ```

How sverify handles it:

- The engine fact bounds Polars's `var` error; sverify's tolerance excludes the overflow range.

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). No upstream issue found.

See: facts [polars-var-bound](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-var-bound).

Found by the upstream-bug sweep of 2026-11-29: engine fact polars-var-bound.

- Checked 2026-11-29 against polars 2.1.0: ungrouped and grouped; DuckDB 2.0.1's var_pop gives 0.0
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the same as on 2.1.0; `var` of \[1e308, 1e308\] is still NaN.


## PL-23: `corr(y, x)` where every `x` is 0.1 gives NaN, or a small correlation of either sign, and `corr(x, x)` …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


`corr(y, x)` where every `x` is 0.1 gives NaN, or a small correlation of either sign, and `corr(x, x)` gives NaN or 1.0. Which one depends on `POLARS_MAX_THREADS` and `POLARS_IDEAL_MORSEL_SIZE`, in memory and on the streaming engine. DuckDB's `corr` of the same data is NaN.

Reproduction:

- ``` python
  # POLARS_MAX_THREADS=3 POLARS_IDEAL_MORSEL_SIZE=1000 python …
  import random, polars as pl
  random.seed(1); n = 100_000
  c = pl.LazyFrame({'x': [0.1] * n, 'y': [random.random() for _ in range(n)]})
  c.select(pl.corr('y', 'x')).collect().item()   # -0.00329 (NaN with 1 or 10 threads)
  c.select(pl.corr('x', 'x')).collect(engine='streaming').item()   # 1.0
  ```

How sverify handles it:

- The engine fact records the spread; sverify proves nothing about `corr` of a degenerate input on Polars.

Status: Reproduced on Polars 2.1.0, the release uv.lock pins; not checked on the latest release (2.2.0). pola-rs/polars#29319 (merged before 2.1.0) fixed a case of it; this one remains.

See: facts [polars-corr-degenerate-ungrouped](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-corr-degenerate-ungrouped); upstream <https://github.com/pola-rs/polars/pull/29319>.

Found by the upstream-bug sweep of 2026-11-29: engine fact polars-corr-degenerate-ungrouped.

- Checked 2026-11-29 against polars 2.1.0: threads 1, 3, 10 and morsel sizes 1000, 50000
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the same as on 2.1.0; this host gave NaN for the repro's settings on both versions.


## PL-24: Type coercion rewrites a comparison with a NULL literal (`==`, `!=`, `<`, …) to `repeat(NULL, count(x))` …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.1.0 bug


Type coercion rewrites a comparison with a NULL literal (`==`, `!=`, `<`, …) to `repeat(NULL, count(x))` unless `x` is a scalar expression (`repeat_opt_bool_ae` in `crates/polars-plan/src/plans/conversion/type_coercion/binary.rs`). The rewrite puts an aggregate where the comparison was elementwise.

Where `x` is a value the streaming engine holds as a scalar in each morsel but `is_scalar_ae` does not see as one, such as a `when/then/otherwise` over a column `with_columns` set to a literal, the repeat's length differs from the morsel's. With 2 or 4 threads the streaming engine then raises `ShapeError: zip node received non-equal length inputs` in a filter; the in-memory engine gives the right rows.

Reproduction:

- ``` python
  import polars as pl  # run with POLARS_MAX_THREADS=2
  lf = pl.LazyFrame({'k': [1, 2, 3, 4, 5]}).with_columns(i=pl.lit(None, pl.Int64))
  x = pl.when(pl.lit(None).cast(pl.Int64) == pl.col('i')).then(None).otherwise(None)
  q = lf.filter(x == pl.lit(None))
  q.explain(optimized=False)   # FILTER null.repeat([when(...).len()])
  q.collect(engine='in-memory')  # 0 rows
  q.collect(engine='streaming')  # ShapeError: zip node received non-equal length inputs
  ```

How sverify handles it:

- The Polars writer writes a comparison with an operand that is NULL on every row (an untyped NULL or a NULL literal) as a NULL Boolean literal, the reference's value, keeping both operands' issues, so Polars never sees `x == NULL` (`compare`, `engines/polars/src/sverify_polars/expr.py`).

Status: Reproduces on Polars 2.1.0, the release uv.lock pins, with 2 or 4 threads (POLARS_MAX_THREADS) on macOS arm64 and Linux x86_64; 1 and 12 threads give the right result. Not run on 2.2.0, the latest release, whose `repeat_opt_bool_ae` (type_coercion/binary.rs) is the same code as main's. No upstream issue found.

See: issues [\#2761](https://github.com/AlexanderNenninger/sverify/issues/2761); files [`engines/polars/src/sverify_polars/expr.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/expr.py), [`engines/polars/tests/test_polars_null_compare.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/tests/test_polars_null_compare.py).

Found by the nightly fuzz (run 46210789830, signature bacf36e5c265, seed 4802; \#2761).

- Checked 2026-11-29 against polars 2.1.0: the repro above with POLARS_MAX_THREADS=2 on macOS arm64; the fuzz plan 200 times per thread count on homelab (Linux x86_64): 2 and 4 threads raise every time, 1 and 12 never; https://github.com/pola-rs/polars/blob/py-2.2.0/crates/polars-plan/src/plans/conversion/type_coercion/binary.rs#L1005-L1030
- Checked 2026-11-30 against polars 2.2.0: Polars 2.2.0: the same as on 2.1.0; the plan still rewrites `x == NULL` to `repeat(NULL, count(x))`.


## PL-25: `sublist_get_indexes` (`crates/polars-compute/src/gather/sublist/list.rs`) keeps the number of elements …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.2.0 bug


`sublist_get_indexes` (`crates/polars-compute/src/gather/sublist/list.rs`) keeps the number of elements before a row in an `IdxSize`, which is a `u32` in the default runtime, and adds each list's length to it without a check. Once the lists of one chunk hold more than 2^32 elements in all, the count wraps, and a later row gets an element of an earlier row.

`list.first` and `list.last` take the same path. There is no error. The in-memory and the streaming engine give the same wrong value. The same data in two chunks is right.

Reproduction:

- ``` python
  import polars as pl, pyarrow as pa  # about 3 GB
  w, rows = 65_536, 32_770
  def chunk(hot):
      bits = bytearray(rows * w // 8)
      if hot: bits[-w // 8] = 1  # the last row's first element is true
      v = pa.Array.from_buffers(pa.bool_(), rows * w, [None, pa.py_buffer(bits)])
      return pa.table({'l': pa.LargeListArray.from_arrays(pa.array(range(0, rows * w + 1, w), pa.int64()), v)})
  df = pl.from_arrow(pa.concat_tables([chunk(False), chunk(True)]), rechunk=False)
  first = pl.col('l').list.get(0)
  df.select(first).to_series()[-1]             # True
  df.rechunk().select(first).to_series()[-1]   # False
  ```

How sverify handles it:

- The Polars writer reads an element of a list, and the first part of a split, as `list.slice(k, 1).list.get(0)`, which is right on such a chunk ([list_element](../reference/sql.Dialect.md#sverify.sql.Dialect.list_element), `engines/polars/src/sverify_polars/lowering.py`).

Status: Reproduced on Polars 2.2.0, the latest release on 2026-12-27; main's source has the same 32-bit count. No upstream issue found.

See: facts [polars-list-index](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/polars-facts.md#polars-list-index); issues [\#6251](https://github.com/AlexanderNenninger/sverify/issues/6251); files [`engines/polars/src/sverify_polars/lowering.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/lowering.py), [`engines/polars/tests/test_polars_renderings.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/tests/test_polars_renderings.py).

Found by reading Polars's source for the bound on a list's length (#5484).

- Checked 2026-12-27 against polars 2.2.0: In memory and streaming on Linux x86_64: 65,540 lists of 65,536 booleans in one chunk, wrong in the 4 rows past element 2^32; the same from `scan_parquet` of a file with one row group.


## PL-26: `pl.when(c).then(x).otherwise(y)` of structs, compared with `==` to a struct column in a filter over a …


<span class="lg-dot lg-dot-closed">unverified</span> Polars 2.2.0 bug


`pl.when(c).then(x).otherwise(y)` of structs, compared with `==` to a struct column in a filter over a cross join, can stop with a `PanicException`: assertion `left == right` failed, in `crates/polars-core/src/chunked_array/mod.rs`. It depends on the rows: where the `when` is NULL on every row it panicked each time on the streaming engine, and the in-memory engine panics on many other rows too.

No join gave wrong rows. The same expression with `.struct.with_fields([])` after it, which changes nothing, never panicked.

Reproduction:

- ``` python
  import polars as pl

  s = pl.Struct({"p": pl.Int64})
  a = pl.LazyFrame({"k": [{"p": 1}, {"p": 3}]}, schema={"k": s})
  b = pl.LazyFrame({"j": [{"p": 1}]}, schema={"j": s})
  k = pl.when(pl.col("k").struct.field("p") < 9).then(None).otherwise(pl.col("k"))
  q = a.join(b, how="cross").filter((k == pl.col("j")).eq_missing(True))
  q.collect(engine="streaming")   # PanicException: assertion `left == right` failed; no rows expected
  ```

How sverify handles it:

- The Polars writer puts `.struct.with_fields([])` after each `CASE` of structs, and gives a struct new field names or wider decimals with `with_fields` in place of a `when` (`relabel`, `engines/polars/src/sverify_polars/expr.py`).

Status: Reproduced on Polars 2.2.0, the latest release on 2027-01-01. A search of the issues for the panic's message found none; main isn't checked.

See: issues [\#7051](https://github.com/AlexanderNenninger/sverify/issues/7051); files [`engines/polars/src/sverify_polars/expr.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/src/sverify_polars/expr.py), [`python/tests/test_struct_field_names.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_struct_field_names.py).

Found by random joins in the review of \#7072 (#7051).

- Checked 2027-01-01 against polars 2.2.0: In memory and streaming on macOS arm64: flat and nested structs and a struct with a list, 400 random joins each. 168 of each panicked in memory and 1 streaming, and none with `with_fields([])`.


# PyIceberg


## PI-1: `data_file_statistics_from_parquet_metadata` returns an empty `nan_value_counts` for every data file the …


<span class="lg-dot lg-dot-settled">fixed upstream</span> PyIceberg 0.12.0 bug fixed in unreleased (main after 0.12.0, apache/iceberg-python#4401)


`data_file_statistics_from_parquet_metadata` returns an empty `nan_value_counts` for every data file the pyarrow writer writes, although its docstring lists the field. The Iceberg spec's bounds leave NaN out, so a reader can trust a float or double column's upper bound only where the NaN count is known to be 0: with the map empty, no file written by pyiceberg gives a usable maximum, and a reader that takes the bound as is (or prunes on it) misses the NaN rows.

Reproduction:

- ``` python
  import pyarrow as pa
  from pyiceberg.catalog.sql import SqlCatalog
  cat = SqlCatalog('c', uri='sqlite:///:memory:', warehouse='file:///tmp/wh')
  cat.create_namespace('db')
  t = cat.create_table('db.p', schema=pa.schema([pa.field('price', pa.float64())]))
  t.append(pa.table({'price': [0.5, float('nan'), 2.5, None]}))
  [dict(task.file.nan_value_counts) for task in t.scan().plan_files()]
  # [{}]; null_value_counts {1: 1}, upper bound 2.5
  ```

How sverify handles it:

- [IcebergSource](../reference/io.IcebergSource.md#sverify.io.IcebergSource) reads file statistics into preconditions (`io/_common.py`, `stats_facts`) and drops a double column's maximum unless every file's NaN count is 0, so on a pyiceberg-written table it proves only the minimum (`tests/test_io_iceberg.py::test_double_statistics_use_the_nan_count`). The fix upstream needs nothing from sverify: a written NaN count of 0 turns the maximum back on.

Status: Reproduces on pyiceberg 0.12.0, the latest release. apache/iceberg-python#4401, merged into main on 2026-11-18, counts the NaNs of top-level float and double columns; no release has it yet. apache/iceberg-python#4396 and \#4130 report it, and \#4131 asks for nested fields.

See: upstream <https://github.com/apache/iceberg-python/pull/4401>, <https://github.com/apache/iceberg-python/issues/4396>, <https://github.com/apache/iceberg-python/issues/4130>; files [`python/src/sverify/io/_common.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_common.py), [`python/tests/test_io_iceberg.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_iceberg.py).

Found by the upstream-bug sweep of 2026-11-29: the comment in python/tests/test_io_iceberg.py.

- Checked 2026-11-29 against pyiceberg 0.12.0, pyarrow 26.0.1: the repro above, a float64 and a float32 column


## PI-2: On Windows pyiceberg cannot open a `file:///C:/...` location, so a table's locations are written as …


<span class="lg-dot lg-dot-closed">unverified</span> PyIceberg 0.12.0 bug


On Windows pyiceberg cannot open a `file:///C:/...` location, so a table's locations are written as `file://C:\...`: the drive in the host and backslashes in the path. That is not a valid file URI (RFC 8089 puts the drive in the path), and other readers fail on it: DuckDB's iceberg extension refuses a host in a file URI, so it reads no table pyiceberg wrote there.

Reproduction:

- On Windows: create a table in a `SqlCatalog` whose warehouse is a local folder, append a row, and read `t.scan().plan_files()[0].file.file_path`: it starts `file://C:\`. Then `iceberg_scan(<metadata_location>)` in DuckDB refuses it.

How sverify handles it:

- sverify's native scan reads a drive in the host as a path (`_scan.file_uri_path`), so its own reads of such a table work. The DuckDB `iceberg_scan` test is skipped on Windows (`tests/test_io_sink_readers.py`, `DUCKDB_READS_PYICEBERG`); sverify itself does not call `iceberg_scan`.

Status: Not reproduced: it needs Windows, and none is at hand. Seen in sverify's Windows CI (#183). apache/iceberg-python#3721 (Windows drive letters read as URI schemes) is related and was closed unmerged; no issue found for the `file://C:\` form.

See: issues [\#183](https://github.com/AlexanderNenninger/sverify/issues/183); upstream <https://github.com/apache/iceberg-python/pull/3721>; files [`python/src/sverify/_scan.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_scan.py), [`python/tests/test_io_sink_readers.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_sink_readers.py).

Found by the upstream-bug sweep of 2026-11-29: the comment in python/tests/test_io_sink_readers.py (#183).

- Checked 2026-11-29 against pyiceberg 0.12.0: not run (no Windows); the claim is from sverify's Windows CI and the test's comment


## PI-3: pyiceberg passes the rows it reads and writes through `ArrowProjectionVisitor`


<span class="lg-dot lg-dot-settled">fixed upstream</span> PyIceberg 0.12.0 bug fixed in unreleased (main after 0.12.0, apache/iceberg-python#4065 and \#4118)


pyiceberg passes the rows it reads and writes through `ArrowProjectionVisitor`. Where a list's elements are structs it rebuilds the list from its offsets and elements, and where a map's values are structs it rebuilds the map; the rebuilt array has no NULLs, so a NULL list or map becomes an empty one, also inside a struct. Lists of lists, lists of maps and maps of lists keep theirs, whatever is inside.

Reproduction:

- Create a table with a column `list<struct<a: int64>>` in a `SqlCatalog`, append `[None, []]` and read the data file with pyarrow: it holds `[[], []]`. Add a file that holds `[None, []]` with `add_files` and scan the table: `[[], []]` again.

How sverify handles it:

- An [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) refuses rows that the projection would change, before it writes. An [IcebergSource](../reference/io.IcebergSource.md#sverify.io.IcebergSource) refuses a node that reads such a column where a data file holds a NULL in it, or can't show that it holds none (`sverify.io._iceberg_files`, ruling 653). A compaction leaves such a file as it is (ruling 657). Both ask the installed pyiceberg with a sample, not its version, so a release with the fixes ends the refusal; `test_the_pinned_pyiceberg_loses_nulls` then fails, and the module goes.

Status: Fixed on pyiceberg's main: lists by apache/iceberg-python#4065 (merged 2026-11-11, reported as \#3833), maps by \#4118 (merged 2026-10-18, reported as \#4114). The latest release, 0.12.0, has neither. Nothing is left to report. pyiceberg's main wasn't run.

See: issues [\#5794](https://github.com/AlexanderNenninger/sverify/issues/5794); upstream <https://github.com/apache/iceberg-python/issues/3833>, <https://github.com/apache/iceberg-python/pull/4065>, <https://github.com/apache/iceberg-python/issues/4114>, <https://github.com/apache/iceberg-python/pull/4118>; files [`python/src/sverify/io/_iceberg_files.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_iceberg_files.py), [`python/src/sverify/io/_iceberg_nulls.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_iceberg_nulls.py), [`python/tests/test_iceberg_nulls.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_iceberg_nulls.py).

Found by \#5794.

- Checked 2026-12-29 against pyiceberg 0.12.0: run: each type of the tests, written and read


## PI-4: `ArrowProjectionVisitor` finds the fields of a data file by id and rebuilds a list from its projected …


<span class="lg-dot lg-dot-open">filed</span> PyIceberg 0.12.0 bug


`ArrowProjectionVisitor` finds the fields of a data file by id and rebuilds a list from its projected elements only where they are structs, and a map only where its values are. A list of lists, a map of lists or a list of maps is cast as the file holds it, and Arrow casts structs by field name: what was projected inside is dropped. A field whose name changed after the file was written is then NULL, and one that has another field's old name has that field's values.

Reproduction:

- Create a table with a column `v` of type `list<list<struct<a: long, b: long>>>`, append `[[{a: 1, b: 2}]]`, rename `v.element.element.a` to `old_a` and `v.element.element.b` to `a`, and scan it: `[[{old_a: None, a: 1}]]`, where Polars's `scan_iceberg` gives `[[{old_a: 1, a: 2}]]`.

How sverify handles it:

- An [IcebergSource](../reference/io.IcebergSource.md#sverify.io.IcebergSource) refuses a node that reads such a column where a data file's fields have other names or ids than the table's, and a compaction leaves the file as it is (`sverify.io._iceberg_files`, ruling 657). It asks the installed pyiceberg with a sample, not its version, so a release with a fix ends the refusal; `test_the_pinned_pyiceberg_misreads_a_rename` then fails, and that module goes. A column that it reads right with fresh names inside, and with the names turned within each struct, opens no file: this assumes that going by name depends on the nesting, not on the file. An [IcebergSink](../reference/io.IcebergSink.md#sverify.io.IcebergSink) refuses a column with such a field whose name pyiceberg changes in the file (`miswritten`, ruling 659).

Status: Reported by others as apache/iceberg-python#5129, with a fix open as \#5130 (both of 2026-12-29); \#4436, a similar fix, was closed unmerged. Nothing is left to report. The issue also names a loss on write, for a field whose name pyiceberg changes in the file. pyiceberg's main at 275a15f has the same lines, read and not run.

See: issues [\#6578](https://github.com/AlexanderNenninger/sverify/issues/6578), [\#6595](https://github.com/AlexanderNenninger/sverify/issues/6595); upstream <https://github.com/apache/iceberg-python/issues/5129>, <https://github.com/apache/iceberg-python/pull/5130>; files [`python/src/sverify/io/_iceberg_files.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_iceberg_files.py), [`python/src/sverify/io/_iceberg_renames.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/_iceberg_renames.py), [`python/tests/test_iceberg_renames.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_iceberg_renames.py), [`python/tests/test_iceberg_field_names.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_iceberg_field_names.py).

Found by \#6578.

- Checked 2026-12-29 against pyiceberg 0.12.0: run: eight nested types, each with a field renamed, swapped, added, dropped, moved and a name used again; and a write of four nested types with the names `first-name`, `first name` and `1st`


# SQLGlot


## SG-1: `qualify` resolves a name in `WHERE`/`GROUP BY`/`HAVING` that is both an input column and an output alias …


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.27.0 bug fixed in 30.30.0


`qualify` resolves a name in `WHERE`/`GROUP BY`/`HAVING` that is both an input column and an output alias as the **alias**; DuckDB resolves it as the **column**.

Reproduction:

- `select a + 1 as a from t group by a having a = 42` with `t(a) = [42]`: DuckDB returns 43, the qualified tree returns nothing.

How sverify handles it:

- The lift refuses such names (#252, b387dcd).

Status: fixed upstream in 30.30.0 ([\#8887](https://github.com/tobymao/sqlglot/issues/8887), PR [\#8898](https://github.com/tobymao/sqlglot/pull/8898)); the repro gives the input column on 30.30.0.

See: upstream <https://github.com/tobymao/sqlglot/issues/8887>, <https://github.com/tobymao/sqlglot/pull/8898>; pull requests [\#252](https://github.com/AlexanderNenninger/sverify/pull/252).

Found by sqllogictest replay through the lift (#252).

- Checked 2026-11-03 against sqlglot 30.29.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, sqlglot main main bdaf7d1, duckdb 2.0.0: repro on 30.27.0, 30.29.0 and main
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0


## SG-2: Transpiling between dialects keeps the text of an operator whose meaning differs: \`transpile("select 7/2", …


<span class="lg-dot lg-dot-closed">not a bug</span> SQLGlot 30.27.0 bug


Transpiling between dialects keeps the text of an operator whose meaning differs: `transpile("select 7/2", read="postgres", write="duckdb")` gives `SELECT 7 / 2` (3 in Postgres, 3.5 in DuckDB). With a schema plus `annotate_types`, it becomes `CAST(TRUNC(a / b) AS BIGINT)` (right value, BIGINT where Postgres gives INTEGER).

Reproduction:

- as stated in the summary

How sverify handles it:

- sverify never uses SQLGlot's transpiler for semantics (#231); the lift's profiles decide. May be a known limitation upstream, not a bug: check their docs and issues first. Ibis 12's `Table.sql(query, dialect=X)` and `Backend.sql(query, dialect=X)` run this transpiler and store only its output, the backend's SQL; the `SQLStringView` keeps neither X nor the original text. sverify reads that stored text in the backend's dialect (#3577, `test_ibis_sql_dialect.py::test_a_transpiled_view_is_read_as_the_text_ibis_stores`): it verifies the SQL the backend runs, which may mean otherwise than the query as written in X. Possible upstream ask, not posted: Ibis keeping the source dialect on the op, so sverify could refuse a transpiled step.

Status: not a bug: out of scope upstream ([\#8531](https://github.com/tobymao/sqlglot/issues/8531), [comment](https://github.com/tobymao/sqlglot/pull/8532#issuecomment-6035457336)). Unchanged on 30.29.0 and main (bdaf7d1, 2026-11-04).

See: issues [\#231](https://github.com/AlexanderNenninger/sverify/issues/231); upstream <https://github.com/tobymao/sqlglot/issues/8531>, <https://github.com/tobymao/sqlglot/pull/8532#issuecomment-6030704299>, <https://github.com/tobymao/sqlglot/pull/8532#issuecomment-6035457336>.

Found by \#231 findings.

- Checked 2026-11-03 against sqlglot 30.29.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, sqlglot main main bdaf7d1, duckdb 2.0.0: repro on 30.27.0, 30.29.0 and main


## SG-3: DuckDB → DataFusion transpiling rewrites some functions with another meaning: `strftime`, top-n \`min(x, …


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.27.0 bug fixed in 30.30.0


DuckDB → DataFusion transpiling rewrites some functions with another meaning: `strftime`, top-n `min(x, n)`, `POSITIONAL`/`ASOF` joins, `TRY`. Only the top-n `min`/`max` part is filed (#8888) and re-checked; the other cases were not re-checked on 2026-11-04.

Reproduction:

- see `tools/sverify_dev/slt.py`'s refusal list

How sverify handles it:

- Obsolete for sverify: the replay no longer transpiles (#264). File only if still present upstream.

Status: The filed part, top-n `min(x, n)`, fixed upstream in 30.30.0 ([\#8888](https://github.com/tobymao/sqlglot/issues/8888), PR [\#8896](https://github.com/tobymao/sqlglot/pull/8896)): writing it to a dialect without top-n warns. The other cases (`strftime`, `POSITIONAL`/`ASOF`, `TRY`) need a DataFusion dialect, which SQLGlot does not have, so there is nothing to report.

See: upstream <https://github.com/tobymao/sqlglot/issues/8541>, <https://github.com/tobymao/sqlglot/issues/8888>, <https://github.com/tobymao/sqlglot/pull/8896>; pull requests [\#201](https://github.com/AlexanderNenninger/sverify/pull/201), [\#264](https://github.com/AlexanderNenninger/sverify/pull/264); files [`python/tools/sverify_dev/slt.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/slt.py).

Found by sqllogictest replay (#201).

- Checked 2026-11-03 against sqlglot 30.29.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, sqlglot main main bdaf7d1, duckdb 2.0.0: top-n case on 30.27.0, 30.29.0 and main
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0


## SG-4: The tokenizer reads every underscore in a number as a digit separator


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.22.0 bug fixed in 30.30.0


The tokenizer reads every underscore in a number as a digit separator. DuckDB reads only an underscore between two digits so; anywhere else it starts an alias.

Reproduction:

- `SELECT 1__2` is 1 (named `__2`) in DuckDB, 12 in SQLGlot; `SELECT 1._5` is 1 (named `_5`), 1.5 in SQLGlot. `1_000` agrees.

How sverify handles it:

- The lift refuses a number with an underscore not between two digits (`_check_numbers`).

Status: fixed upstream in 30.30.0 ([\#8889](https://github.com/tobymao/sqlglot/issues/8889), PR [\#8892](https://github.com/tobymao/sqlglot/pull/8892)); the repro matches DuckDB on 30.30.0.

See: upstream <https://github.com/tobymao/sqlglot/issues/8889>, <https://github.com/tobymao/sqlglot/pull/8892>; files [`engines/duckdb/src/sverify_duckdb/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/sql.py).

Found by sqllogictest replay through the lift, `parser/digit_separators.test`, `parser/unquoted_underscore_digit_identifiers.test`.

- Checked 2026-11-03 against sqlglot 30.29.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, sqlglotc 30.29.0, sqlglot main main bdaf7d1, duckdb 2.0.0: repro on 30.22.0, 30.29.0 (pure Python and sqlglotc) and main (pure Python)
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0


## SG-5: `qualify` expands `t.*` of the right table of a `JOIN … USING` without the `USING` columns; DuckDB keeps …


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.22.0 bug fixed in 30.30.0


`qualify` expands `t.*` of the right table of a `JOIN … USING` without the `USING` columns; DuckDB keeps them in `t.*` (only `*` shows them once).

Reproduction:

- `SELECT a.*, b.* FROM a JOIN b USING (i)`: DuckDB gives 4 columns, the qualified tree 3.

How sverify handles it:

- The lift refuses `t.*` in a SELECT with a USING or NATURAL join, where `qualify` leaves the keys out of the right table's columns (`_check_using`).

Status: fixed upstream in 30.30.0 ([\#8890](https://github.com/tobymao/sqlglot/issues/8890), PR [\#8893](https://github.com/tobymao/sqlglot/pull/8893)); the repro keeps the `USING` columns in `t.*` on 30.30.0.

See: upstream <https://github.com/tobymao/sqlglot/issues/8890>, <https://github.com/tobymao/sqlglot/pull/8893>; files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py).

Found by replay, `join/empty_joins.test`.

- Checked 2026-11-03 against sqlglot 30.29.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, sqlglot main main bdaf7d1, duckdb 2.0.0: repro on 30.22.0, 30.29.0 and main
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0


## SG-6: DuckDB's `TABLE t` (`SELECT * FROM t`) does not parse: as a set operation's operand it fails, and on its …


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.22.0 bug fixed in 30.30.0


DuckDB's `TABLE t` (`SELECT * FROM t`) does not parse: as a set operation's operand it fails, and on its own it parses as an alias.

Reproduction:

- `SELECT 1 EXCEPT ALL TABLE t`: "Required keyword: 'expression' missing for Except"; `(TABLE a EXCEPT ALL TABLE b)`: "Expecting )"; `TABLE t` gives `Alias(Column)`.

How sverify handles it:

- The lift and the replay write it out as `(SELECT * FROM t)` on SQLGlot's own tokens before parsing (`sql_lift.expand_table_shorthand`, \#344).

Status: fixed upstream in 30.30.0 ([\#8891](https://github.com/tobymao/sqlglot/issues/8891), PR [\#8897](https://github.com/tobymao/sqlglot/pull/8897)); `TABLE t` parses as `SELECT * FROM t` on 30.30.0.

See: issues [\#344](https://github.com/AlexanderNenninger/sverify/issues/344); upstream <https://github.com/tobymao/sqlglot/issues/8891>, <https://github.com/tobymao/sqlglot/pull/8897>; files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py).

Found by sqllogictest replay through the lift (#344), `setops/`.

- Checked 2026-11-03 against sqlglot 30.29.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, sqlglot main main bdaf7d1, duckdb 2.0.0: repro on 30.22.0, 30.29.0 and main; postgres/mysql on 30.29.0 and main
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0


## SG-7: From 30.18, `Drop` reads its names from `expressions`, and one given as `this` is not written


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.18.0-30.35.0 bug fixed in the Ibis release after 12.0.0 (unreleased; on main since f73d329)


From 30.18, `Drop` reads its names from `expressions`, and one given as `this` is not written. Ibis 12.0.0 passes `this`, so its DuckDB `create_table`, which drops a temporary view, fails. Ibis 12 allows any `sqlglot>=23.4`.

Reproduction:

- `sge.Drop(kind="VIEW", this="t", exists=True).sql("duckdb")` is `DROP VIEW IF EXISTS` (30.17: `DROP VIEW IF EXISTS t`); `ibis.duckdb.connect().create_table("x", pa.table({"a": [1]}))` fails with DuckDB's "syntax error at or near EXISTS".

How sverify handles it:

- sverify supports `sqlglot>=30.8.0,<30.36`, for users and development alike (#2955). It never calls Ibis's `create_table`, and Ibis 12 admits any `sqlglot>=23.4`, so the earlier cap below 30.18 (#442) only held back users' own Ibis code; \#2955 lifted it. Users who call Ibis's DuckDB `create_table` pin `sqlglot<30.18` until the Ibis release after 12.0.0. `test_sg7_record_follows_the_locked_ibis` fails once the lock takes that release, so this record gets its fix version.

Status: Fixed on Ibis main by [\#12104](https://github.com/ibis-project/ibis/pull/12104) (f73d329, 2026-11-02), not released: Ibis 12.0.0 is the latest release. The report, [ibis#12124](https://github.com/ibis-project/ibis/issues/12124), is still open.

See: issues [\#442](https://github.com/AlexanderNenninger/sverify/issues/442); upstream <https://github.com/ibis-project/ibis/issues/12124>, <https://github.com/ibis-project/ibis/pull/12104>, <https://github.com/ibis-project/ibis/issues/12101>; files [`python/pyproject.toml`](https://github.com/AlexanderNenninger/sverify/blob/main/python/pyproject.toml), [`python/tests/test_dependencies.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_dependencies.py).

Found by homelab cycling demo (#442).

- Checked 2026-11-03 against sqlglot 30.29.0, ibis-framework 12.0.0: against the latest releases
- Checked 2026-11-04 against sqlglot 30.29.0, ibis-framework 12.0.0, ibis main main f73d329, sqlglot main main bdaf7d1, duckdb 1.5.6: Ibis 12.0.0 with sqlglot 30.17.0/30.18.0/30.29.0/main; Ibis main with sqlglot 30.29.0
- Checked 2026-11-07 against sqlglot 30.30.0, ibis-framework 12.0.0: triage: release and issue state checked
- Checked 2026-12-04 against sqlglot 30.35.0, ibis-framework 12.0.0: ibis 12.0.0 is still the latest release; ibis#12104 merged 2026-11-02 is not yet shipped. Cap stays. fakesnow 0.13 now requires sqlglot~=30.35.0; development override updated from ~=30.22.0 to ~=30.35.0 (#2955).
- Checked 2026-12-10 against sqlglot 30.40.0, ibis-framework 12.0.0: Ibis 12.0.0 (2026-02-07) is still the latest release; ibis#12104 is on main only. The sqlglot cap below 30.18 is lifted (#2955).


## SG-8: In the DuckDB dialect, an interval string of one unit followed by `ago` loses the `ago`: \`INTERVAL '1 day …


<span class="lg-dot lg-dot-open">filed</span> SQLGlot 30.17.0-30.29.0 bug


In the DuckDB dialect, an interval string of one unit followed by `ago` loses the `ago`: `INTERVAL '1 day ago'` reads as `INTERVAL '1' DAY`, a positive interval, where DuckDB negates it. A string of several units keeps its text (`INTERVAL '2 days 3 hours ago'`).

Reproduction:

- ``` python
  import sqlglot
  sqlglot.parse_one("SELECT INTERVAL '1 day ago'", read="duckdb").sql("duckdb")
  ```

- observed: `SELECT INTERVAL '1' DAY`; DuckDB 2.0.0 gives `SELECT INTERVAL '1 day ago'` as `-1 day`.

How sverify handles it:

- The SQL lift refuses an INTERVAL string with `ago`, from the tokens, before parsing (`_check_intervals`, \#626)

Status: Filed as [tobymao/sqlglot#9429](https://github.com/tobymao/sqlglot/issues/9429) on 2026-11-30: `INTERVAL '1 day ago'` becomes `INTERVAL '1' DAY` (Postgres read too); the report includes a one-line fix in `_parse_interval_span`, checked on the repro only. Reproduces on 30.35.0 and main (cce8bd3bf7).

See: issues [\#626](https://github.com/AlexanderNenninger/sverify/issues/626); upstream <https://github.com/tobymao/sqlglot/issues/9429>; files [`engines/duckdb/src/sverify_duckdb/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/sql.py), [`python/tests/test_sql_lift_temporal.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_temporal.py).

Found by the characterization pipeline's round 3 (DuckDB's `test_interval.test` L93 replayed through `sverify_dev.slt`).

- Checked 2026-11-04 against sqlglot 30.29.0, duckdb 2.0.0: also 30.17.0 and 30.22.0
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0; main read; tobymao/sqlglot searched
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf: Reproduces on 30.35.0 and main: `INTERVAL '1 day ago'` becomes `INTERVAL '1' DAY`. No duplicate; related only: tobymao/sqlglot#3523 (closed).
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7: Report drafted and filed (sqlglot#9429); repro in the reports folder, run on 30.35.0 and main.


## SG-9: DuckDB's `agg(x) EXPORT_STATE` modifier parses as the column alias `EXPORT_STATE` of the aggregate's value


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.22.0 bug


DuckDB's `agg(x) EXPORT_STATE` modifier parses as the column alias `EXPORT_STATE` of the aggregate's value.

Reproduction:

- `sqlglot.parse_one("SELECT sum(i) EXPORT_STATE FROM t", read="duckdb")` gives `Alias(this=Sum(i), alias=EXPORT_STATE)`; DuckDB returns the aggregate's state (a struct), not its value.

How sverify handles it:

- The lift refuses an unquoted alias named EXPORT_STATE that follows a closing parenthesis without AS (`sql_lift.parse._check_export_state`).

Status: Reproduces on 30.30.0, the latest release; main (b99f5d58b1, 2026-11-07) has no `EXPORT_STATE` in the DuckDB dialect or the parser, read in the source. No upstream issue found.

See: issues [\#810](https://github.com/AlexanderNenninger/sverify/issues/810); files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_aggregates.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_aggregates.py).

Found by sqllogictest replay through the lift (#810), `aggregate/aggregate_state_export/ordered_aggregate_export_state.test`.

- Checked 2026-11-06 against sqlglot 30.22.0, duckdb 2.0.0: repro on the pinned release
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0; main read; tobymao/sqlglot searched
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf: Reproduces on 30.35.0 and main: parsed as the alias `EXPORT_STATE`. No duplicate.


## SG-10: In the DuckDB dialect, the operator `~` reads as `RegexpFullMatch`, which writes `REGEXP_FULL_MATCH(s, p)`


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.22.0 bug fixed in 30.30.0


In the DuckDB dialect, the operator `~` reads as `RegexpFullMatch`, which writes `REGEXP_FULL_MATCH(s, p)`. DuckDB 2.0's `~` matches anywhere in the string, as `regexp_matches` does (its setting `regex_match_operator_semantics` chooses), so `'abc' ~ 'b'` is true in DuckDB and false as SQLGlot reads it. `!~` likewise.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.transpile("SELECT 'abc' ~ 'b'", read="duckdb", write="duckdb")
  ```

- observed: `["SELECT REGEXP_FULL_MATCH('abc', 'b')"]`; DuckDB 2.0.0 gives `SELECT 'abc' ~ 'b'` as `true` and `SELECT regexp_full_match('abc', 'b')` as `false`.

How sverify handles it:

- None since SQLGlot 30.30.0, which reads `~` and `!~` as `regexp_matches`: the SQL lift lifts both, as it lifts `regexp_matches` and `regexp_full_match` written as functions (#808). The lift refused the operators from the tokens until \#4351.

Status: fixed upstream in 30.30.0 by PR [\#8840](https://github.com/tobymao/sqlglot/pull/8840) ("parse ~ as a partial regex match from DuckDB 2.0"): `'abc' ~ 'b'` reads as `REGEXP_MATCHES` on 30.30.0.

See: issues [\#808](https://github.com/AlexanderNenninger/sverify/issues/808); upstream <https://github.com/tobymao/sqlglot/pull/8840>; files [`python/tests/test_sql_lift_strings.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_strings.py).

Found by the replay of DuckDB's sqllogictests (`function/string/regex_operators.test` L11, `test_similar_to.test` L87) through `sverify_dev.slt`, on \#894.

- Checked 2026-11-06 against sqlglot 30.22.0, duckdb 2.0.0
- Checked 2026-11-07 against sqlglot 30.30.0, sqlglot main b99f5d58b1: triage: repro run on 30.30.0; tobymao/sqlglot searched
- Checked 2026-12-19 against sqlglot 30.35.0, duckdb 2.0.0: the guard removed (#4351): `'abc' ~ 'b'` lifts and agrees with DuckDB


## SG-11: SQLGlot parses a chain of set operations left to right at one level of precedence: \`a UNION ALL b …


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.22.0 bug fixed in 30.26.0


SQLGlot parses a chain of set operations left to right at one level of precedence: `a UNION ALL b INTERSECT ALL c` reads as `(a UNION ALL b) INTERSECT ALL c`. SQL, DuckDB and Spark bind INTERSECT tighter than UNION and EXCEPT, `a UNION ALL (b INTERSECT ALL c)`, so the tree means other rows than the engines give. The DuckDB and Spark dialects both read it so.

Reproduction:

- ``` python
  import sqlglot
  t = sqlglot.parse_one("SELECT x FROM a EXCEPT SELECT x FROM b UNION ALL SELECT x FROM a INTERSECT ALL SELECT x FROM b", read="duckdb")
  type(t).__name__, type(t.this).__name__  # ('Intersect', 'Union')
  ```

- observed: the root is the INTERSECT. With a = {1, 1, 2, 3} and b = {1, 2, 2}, DuckDB 2.0.0 gives {1, 2, 3} (INTERSECT first) and the left-to-right reading gives {1, 2}.

How sverify handles it:

- No workaround since \#3578: the floor, 30.35.0, is past the fix, so the lift reads `a UNION b INTERSECT c` as DuckDB and Spark do and the refusal is gone. `test_intersect_after_union_binds_first` lifts it.

Status: Fixed in 30.26.0 by [tobymao/sqlglot#8704](https://github.com/tobymao/sqlglot/pull/8704) (respect dialect `INTERSECT` precedence): on 30.35.0 and main, `a UNION ALL b INTERSECT ALL c` parses as `a UNION ALL (b INTERSECT ALL c)` for DuckDB and Spark. sverify requires `sqlglot>=30.35.0` (#3578), past the fix.

See: issues [\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615); upstream <https://github.com/tobymao/sqlglot/pull/8704>; files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py).

Found by the replay of Spark's golden files through the Spark SQL lift (`results/intersect-all.sql.out` L162 and L181, \#2615), then checked on DuckDB.

- Checked 2026-11-28 against sqlglot 30.22.0, duckdb 2.0.0
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: 30.22.0 still reads INTERSECT left to right; 30.35.0 and main bind it tighter (root `Union`, right child `Intersect`), for DuckDB and Spark.


## SG-12: SQLGlot's parser drops a unary plus: `SELECT + '1'` parses to the bare string literal `'1'`


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.22.0 bug


SQLGlot's parser drops a unary plus: `SELECT + '1'` parses to the bare string literal `'1'`. Spark reads a unary plus over a string as a cast to DOUBLE (`+ '1'` is 1.0), so the tree means another value than Spark gives.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.parse_one("SELECT + '1' FROM t", read="spark").sql("spark")  # "SELECT '1' FROM t"
  ```

- observed: the plus is gone. Spark 4.3.0 gives 1.0 of type DOUBLE (`typeCoercion/native/promoteStrings.sql.out` L3838).

How sverify handles it:

- The Spark SQL lift refuses a unary plus in the text before parsing (`_check_unary_plus`).

Status: Reproduces on SQLGlot 30.22.0 (then the development pin; the lock is on 30.35.0 since \#2955), on 30.35.0, the latest release, and on main (cce8bd3bf7, 2026-11-30). No upstream issue found (searched 2026-11-30).

See: issues [\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615); files [`engines/spark/src/sverify_spark/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/sql.py), [`engines/spark/tests/test_sql_lift_spark.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_sql_lift_spark.py).

Found by the replay of Spark's golden files through the Spark SQL lift (`results/typeCoercion/native/promoteStrings.sql.out` L3838, \#2615).

- Checked 2026-11-28 against sqlglot 30.22.0, spark 4.3.0
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: `SELECT + '1'` still writes `SELECT '1'`. Searched tobymao/sqlglot issues and PRs: none.


## SG-13: SQLGlot's `qualify` raises a ValueError on a semi or anti join with USING whose key the query names …


<span class="lg-dot lg-dot-settled">fixed upstream</span> SQLGlot 30.22.0 bug fixed in 30.23.0


SQLGlot's `qualify` raises a ValueError on a semi or anti join with USING whose key the query names unqualified: `SELECT k FROM a LEFT SEMI JOIN b USING (k)` fails building `coalesce()` of no arguments, since a semi join leaves no right-side column to coalesce with.

Reproduction:

- ``` python
  import sqlglot
  from sqlglot.optimizer.qualify import qualify
  t = sqlglot.parse_one("SELECT k FROM a LEFT SEMI JOIN b USING (k)", read="spark")
  qualify(t, schema={"a": {"k": "string"}, "b": {"k": "string"}}, dialect="spark")
  ```

- observed: ValueError: Required keyword: 'this' missing for Coalesce. Spark 4.3.0 runs the query (`using-join.sql.out` L135).

How sverify handles it:

- No workaround since \#3578: the floor, 30.35.0, is past the fix, so `qualify` resolves the unqualified key and the refusal is gone. `test_a_semi_join_with_using_lifts` lifts it.

Status: Fixed in 30.23.0 by [tobymao/sqlglot#8592](https://github.com/tobymao/sqlglot/pull/8592) (qualify bare USING columns after SEMI/ANTI JOIN, closing \#8590): on 30.35.0 and main, `qualify` resolves `SELECT k FROM a LEFT SEMI JOIN b USING (k)` to `a.k`. sverify requires `sqlglot>=30.35.0` (#3578), past the fix.

See: issues [\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615); upstream <https://github.com/tobymao/sqlglot/pull/8592>; files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py).

Found by the replay of Spark's golden files through the Spark SQL lift (`results/using-join.sql.out` L135 and L162, \#2615).

- Checked 2026-11-28 against sqlglot 30.22.0, spark 4.3.0
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: 30.22.0 raises the ValueError; 30.35.0 and main qualify to `a.k`.


## SG-14: SQLGlot binds the IS predicates (`IS [NOT] NULL`, `IS [NOT] TRUE`/`FALSE`, `ISNULL`, `NOTNULL`, \`IS \[NOT\] …


<span class="lg-dot lg-dot-open">filed</span> SQLGlot 30.22.0 bug


SQLGlot binds the IS predicates (`IS [NOT] NULL`, `IS [NOT] TRUE`/`FALSE`, `ISNULL`, `NOTNULL`, `IS [NOT] DISTINCT FROM`) tighter than a comparison: `a = b IS NULL` reads as `a = (b IS NULL)`, and `a IS DISTINCT FROM b = c` as `(a IS DISTINCT FROM b) = c`. DuckDB binds them looser, as SQL and Postgres do: `(a = b) IS NULL` and `a IS DISTINCT FROM (b = c)`. Spark binds all of its predicates looser than a comparison, `IN`, `BETWEEN`, `LIKE`, `ILIKE` and `RLIKE` among them: `a = b IN (x)` is `(a = b) IN (x)` to Spark and `a = (b IN (x))` to SQLGlot. The DuckDB and Spark dialects both read them so, and SQLGlot writes the tree back without the parentheses that would keep its own reading.

Reproduction:

- ``` python
  import sqlglot
  t = sqlglot.parse_one("SELECT c = c IS NULL", read="duckdb").expressions[0]
  type(t).__name__, type(t.expression).__name__  # ('EQ', 'Is')
  ```

- observed: `SELECT NULL = false IS NULL` is TRUE on DuckDB 2.0.0 (`(NULL = false) IS NULL`) and NULL in SQLGlot's reading. `SELECT 1 IS DISTINCT FROM 2 = false` is TRUE on DuckDB (`1 IS DISTINCT FROM (2 = false)`) and FALSE in SQLGlot's. On Spark 4.3, `SELECT 1 = 2 IN (false)` is TRUE (`(1 = 2) IN (false)`), and SQLGlot's reading `1 = (2 IN (false))` does not type-check.

How sverify handles it:

- The SQL lift refuses a predicate of the dialect's `Surface.loose` (DuckDB: the IS predicates; Spark: those and IN, BETWEEN, LIKE, ILIKE, RLIKE) written without parentheses as the operand of a comparison or a range predicate (`_check_predicate_precedence`), naming the parentheses that say which operand is meant. A parenthesised operand is a `Paren` node to SQLGlot and lifts as written, and a left operand that ends its text (`a IS NULL = c`) reads alike both ways and is kept.

Status: Filed as [tobymao/sqlglot#9428](https://github.com/tobymao/sqlglot/issues/9428) on 2026-11-30: Spark half filed with SG-18 as one report; the DuckDB half is fixed in 30.24.0 (#8676). Reproduces on 30.35.0 and main (cce8bd3bf7).

See: issues [\#2663](https://github.com/AlexanderNenninger/sverify/issues/2663); upstream <https://github.com/tobymao/sqlglot/issues/9428>, <https://github.com/tobymao/sqlglot/pull/8676>; files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`engines/spark/src/sverify_spark/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/sql.py), [`python/tests/test_sql_lift_core.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_core.py), [`engines/spark/tests/test_sql_lift_spark.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_sql_lift_spark.py).

Found by an audit of the lift's operator precedence: every pair of DuckDB operators, parsed by SQLGlot, fully parenthesised and compared with DuckDB on constants, then oracle A (`sverify_dev.lift.check`) on `c = c IS NULL` and `a IS DISTINCT FROM b = false`, and the Spark lift against Spark 4.3.

- Checked 2026-11-28 against sqlglot 30.22.0, duckdb 2.0.0, spark 4.3.0
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: 30.22.0 reads both halves wrongly; 30.35.0 and main fix DuckDB's IS predicates, and Spark's `a = b IN (x)` still parses as `a = (b IN (x))`.
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7: Report drafted and filed (sqlglot#9428); repro in the reports folder, run on 30.35.0 and main.
- Checked 2026-12-05 against sqlglot 30.35.0, sqlglot (pinned) 30.22.0: 30.35.0 reads the Spark IS predicates as Spark does too (`p = p IS NULL` as `(p = p) IS NULL`), so the lift keeps them there; IN, BETWEEN and LIKE are still read tighter and refused (`test_is_beside_a_comparison_is_refused_or_read_as_spark_does`).


## SG-15: SQLGlot's `qualify` expands stars after a join with USING or NATURAL to fewer columns than the engines give


<span class="lg-dot lg-dot-open">filed</span> SQLGlot 30.22.0 bug


SQLGlot's `qualify` expands stars after a join with USING or NATURAL to fewer columns than the engines give. `SELECT a.*, b.* FROM a NATURAL JOIN b` leaves the key out of `b.*`, and `SELECT * FROM a NATURAL JOIN b JOIN c ON a.k = c.k` (or `JOIN b USING (k)` before the ON join) drops `c.k`. DuckDB and Spark keep both columns.

Reproduction:

- ``` python
  import sqlglot
  from sqlglot.optimizer.qualify import qualify
  schema = {t: {"k": "string", f"v{i}": "int"} for i, t in enumerate(["a", "b", "c"], 1)}
  q = "SELECT * FROM a NATURAL JOIN b JOIN c ON a.k = c.k"
  qualify(sqlglot.parse_one(q, read="duckdb"), schema=schema).sql()  # four columns: k, v1, v2, v3
  ```

- observed: four columns. DuckDB 2.0.0 and Spark 4.3.0 give five, k, v1, v2, k, v3 (`natural-join.sql.out` L305). `a.*, b.*` over the NATURAL JOIN: three, where both engines give four (L157).

How sverify handles it:

- The SQL lift refuses `t.*` in a SELECT with a USING or NATURAL join, and `*` over a chain of joins that `qualify` expands to fewer columns than the engines (`_check_using`, `_star_chain_kept`), naming the column list.

Status: Filed as [tobymao/sqlglot#9426](https://github.com/tobymao/sqlglot/issues/9426) on 2026-11-30: `qualify` drops `c.k` from `SELECT * FROM a NATURAL JOIN b JOIN c ON a.k = c.k` (and the USING form); the report includes a one-line fix in `_expand_stars`, checked on the repro only. Reproduces on 30.35.0 and main (cce8bd3bf7).

See: issues [\#2679](https://github.com/AlexanderNenninger/sverify/issues/2679), [\#2615](https://github.com/AlexanderNenninger/sverify/issues/2615); upstream <https://github.com/tobymao/sqlglot/issues/9426>; files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py).

Found by the replay of Spark's golden files through the Spark SQL lift, once it compared the golden schema (`results/natural-join.sql.out` L157, L281-L329, \#2615), then checked on DuckDB (#2679).

- Checked 2026-11-28 against sqlglot 30.22.0, duckdb 2.0.0, spark 4.3.0
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: `qualify` still expands `SELECT * FROM a NATURAL JOIN b JOIN c ON a.k = c.k` to four columns. Searched tobymao/sqlglot issues and PRs: none.
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7: Report drafted and filed (sqlglot#9426); repro in the reports folder, run on 30.35.0 and main.


## SG-16: The DuckDB dialect reads `l[i]` with a 1-based offset and subtracts 1 from every constant index, negative …


<span class="lg-dot lg-dot-open">filed</span> SQLGlot 30.22.0 bug


The DuckDB dialect reads `l[i]` with a 1-based offset and subtracts 1 from every constant index, negative ones too. DuckDB's `l[-1]` is the last element; transpiled to Spark it is `l[-2]`.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.transpile('SELECT l[-1], l[1] FROM t', read='duckdb', write='spark')
  # ['SELECT l[-2], l[0] FROM t']
  ```

How sverify handles it:

- The SQL lift adds the 1 back for negative indices (`sql_lift/nested.py`).

Status: Filed as [tobymao/sqlglot#9430](https://github.com/tobymao/sqlglot/issues/9430) on 2026-11-30: DuckDB `l[-1]` transpiles to Spark `l[-2]`, which raises `INVALID_ARRAY_INDEX` under ANSI (NULL without); the report suggests `ELEMENT_AT(l, -1)`. Reproduces on 30.35.0 and main (cce8bd3bf7); Spark 4.3.0 output captured.

See: upstream <https://github.com/tobymao/sqlglot/issues/9430>; files [`python/src/sverify/sql_lift/nested.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/nested.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in python/src/sverify/sql_lift/nested.py.

- Checked 2026-11-29 against sqlglot 30.22.0: the repro above
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: DuckDB `l[-1]` still transpiles to Spark `l[-2]`. Searched tobymao/sqlglot issues and PRs: none.
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, pyspark 4.3.0: Report drafted and filed (sqlglot#9430); repros `SG-16.py` and `SG-16-spark.py` in the reports folder.


## SG-17: The Spark dialect parses `parse_json(s)` to `ParseJSON` and writes it as its argument, so \`SELECT …


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.22.0 bug


The Spark dialect parses `parse_json(s)` to `ParseJSON` and writes it as its argument, so `SELECT parse_json('{}')` becomes `SELECT '{}'`, a string where Spark 4 gives a VARIANT. Databricks keeps `PARSE_JSON`, and `try_parse_json` survives.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.transpile("SELECT parse_json('{}') AS j", read='spark', write='spark')
  # ["SELECT '{}' AS j"]
  ```

How sverify handles it:

- The Spark replay refuses a statement whose text does not parse back to the same tree (`spark_replay.py`).

Status: Reproduces on SQLGlot 30.22.0 (then the development pin; the lock is on 30.35.0 since \#2955), on 30.35.0, the latest release, and on main (cce8bd3bf7, 2026-11-30). No upstream issue found (searched 2026-11-30).

See: files [`python/tools/sverify_dev/spark_replay.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/spark_replay.py), [`python/tests/test_spark_replay.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_spark_replay.py).

Found by the upstream-bug sweep of 2026-11-29: python/tools/sverify_dev/spark_replay.py.

- Checked 2026-11-29 against sqlglot 30.22.0: spark and databricks round trips
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: Spark `parse_json('{}')` still writes back as `'{}'`. Searched tobymao/sqlglot issues and PRs: none.


## SG-18: Spark gives `=`, `==`, `<>`, `!=`, `<`, `<=`, `>` and `>=` one precedence level, evaluated left to right …


<span class="lg-dot lg-dot-open">filed</span> SQLGlot 30.22.0 bug


Spark gives `=`, `==`, `<>`, `!=`, `<`, `<=`, `>` and `>=` one precedence level, evaluated left to right (sql-ref-operators.md). SQLGlot's Spark dialect keeps the base parser's two levels, equality below comparison, so `a = b < c` parses as `a = (b < c)` and `a <> b < c` as `a <> (b < c)`, while `a < b = c` is `(a < b) = c`. Spark returns false for `false = true < false`; the tree SQLGlot builds evaluates to true, and it writes the expression back without parentheses, so a transpile to a dialect that follows the tree changes the result.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.parse_one('SELECT false = true < false', read='spark').expressions[0]
  # EQ(this=Boolean(False), expression=LT(Boolean(True), Boolean(False)))
  ```

  Spark 4.3.0: `SELECT false = true < false, (false = true) < false, false = (true < false)` gives `false, false, true`.

How sverify handles it:

- Spark's lift refuses `a = b < c` and `a <> b < c`, an equality whose right operand is an unparenthesised order comparison (`_comparison_chain` in `sverify_spark.sql`), naming SG-18; `a < b = c` and parenthesised chains read alike in both. The replay of Spark's own tests (`sverify_dev.spark_replay`) reads through the same lift.

Status: Filed as [tobymao/sqlglot#9428](https://github.com/tobymao/sqlglot/issues/9428) on 2026-11-30: filed with SG-14's Spark half as one report on Spark's comparison and predicate precedence; Spark 4.3.0 output captured (`false = true < false` is FALSE, the tree's reading TRUE, `simplify` gives a TRUE expression). Reproduces on 30.35.0 and main (cce8bd3bf7).

See: upstream <https://github.com/tobymao/sqlglot/issues/9428>; files [`engines/spark/tests/test_sql_lift_spark.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_sql_lift_spark.py), [`engines/spark/src/sverify_spark/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/sql.py), [`python/tools/sverify_dev/spark_replay.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/spark_replay.py).

Found by the upstream-bug sweep of 2026-11-29: a Spark probe of comparison chains.

- Checked 2026-11-29 against sqlglot 30.22.0, pyspark 4.3.0: the repro above; Spark's precedence table at https://github.com/apache/spark/blob/v4.3.0/docs/sql-ref-operators.md (level 9, left to right)
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7, sqlglot (pinned) 30.22.0: `false = true < false` still parses as `false = (true < false)`. Searched tobymao/sqlglot issues and PRs: none.
- Checked 2026-11-30 against sqlglot 30.35.0, sqlglot main cce8bd3bf7: Report drafted and filed (sqlglot#9428); repro in the reports folder, run on 30.35.0 and main.


## SG-19: Each step of a pipe query reads the rows of the step before


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.35.0 bug


Each step of a pipe query reads the rows of the step before. SQLGlot adds `WHERE`, `ORDER BY` and `LIMIT` steps to the SELECT it has so far, so a filter or an order after a limit runs before it, and a filter after a GROUP BY query becomes its WHERE. `|> AGGREGATE … GROUP BY 1` puts the ordinal into the SELECT list, where it is the constant 1.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.parse_one('FROM t |> LIMIT 1 |> WHERE x > 1', read='spark').sql('spark')
  # SELECT * FROM t WHERE x > 1 LIMIT 1
  sqlglot.parse_one('FROM t |> AGGREGATE max(y) AS s GROUP BY 1', read='spark').sql('spark')
  # WITH __tmp1 AS (SELECT 1, MAX(y) AS s FROM t GROUP BY 1) SELECT * FROM __tmp1
  ```

  Spark's golden file pipe-operators.sql.out (v4.3.0, line 2880) gives `x = 3, y = 4` for `select 3 as x, 4 as y |> aggregate group by 1, 2`.

How sverify handles it:

- The lift refuses the `|>` token in every dialect (`sql_lift.parse._check_pipe`). sverify-dbt and the OpenLineage reader give the lift the text as written. Fabric's preamble reader writes its query back from the tree, so it looks for the token itself. Not caught: `con.sql` or `t.alias(…).sql` of Ibis with `dialect="spark"` on a backend of another dialect, where Ibis transpiles the text through SQLGlot before sverify sees it.

Status: Reproduces on 30.41.0, the latest release. A search of tobymao/sqlglot's issues and pull requests for the pipe aggregate found none.

See: issues [\#5276](https://github.com/AlexanderNenninger/sverify/issues/5276); files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py), [`engines/spark/tests/test_sql_lift_spark.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_sql_lift_spark.py), [`dbt/src/sverify_dbt/check.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/src/sverify_dbt/check.py), [`dbt/tests/test_adapters.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/tests/test_adapters.py), [`python/src/sverify/openlineage.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/openlineage.py), [`engines/fabric/src/sverify_fabric/preamble.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/src/sverify_fabric/preamble.py).

Found by the dry replay of Spark's golden files for \#3499.

- Checked 2026-12-23 against sqlglot 30.41.0: the repro, on 30.35.0 (pinned) and 30.41.0 (latest)


## SG-20: `MappingSchema` and `qualify_tables` give each name to `parse_identifier`, which parses it


<span class="lg-dot lg-dot-closed">duplicate</span> SQLGlot 30.35.0 bug


`MappingSchema` and `qualify_tables` give each name to `parse_identifier`, which parses it. `$id`, `@id`, `:id`, `"id"`, `'id'` and `id;` come back as `id`, so two columns of a table become one, and `SELECT *` loses a column without a word.

Reproduction:

- ``` python
  from sqlglot import parse_one
  from sqlglot.optimizer.qualify import qualify
  schema = {'z': {'id': 'int', '$id': 'int'}}
  qualify(parse_one('SELECT * FROM z', read='duckdb'), schema=schema, dialect='duckdb').sql('duckdb')
  # SELECT "z"."id" AS "id" FROM "z" AS "z"
  ```

How sverify handles it:

- `sql_lift.surface.named_schema` normalizes the names itself and gives SQLGlot a schema it doesn't parse, for the lift and for the lineage of a query. `keyed_table` reads an input's key, and `_resolve_tables` gives a table with such a name its alias. The metamorphic test of `_sql_lift.NAME_QUERIES` checks each place a name goes.

Status: Reproduces on 30.41.0, the latest release. \#9685 reports it for a table's name, and its fix, the open \#9689, makes a parameter or placeholder a name again. A schema's name with quotes, `"id"`, or with a comment or `;` still loses them there.

See: issues [\#6359](https://github.com/AlexanderNenninger/sverify/issues/6359); upstream <https://github.com/tobymao/sqlglot/issues/9685>, <https://github.com/tobymao/sqlglot/pull/9689>; files [`python/src/sverify/sql_lift/surface.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/surface.py), [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/src/sverify/_lineage.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/_lineage.py), [`python/tests/_sql_lift.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/_sql_lift.py), [`python/tests/test_sql_lift_name_case.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_name_case.py).

Found by the SQL search with untidy column names.

- Checked 2026-12-27 against sqlglot 30.41.0: the repro, on 30.35.0 (pinned) and 30.41.0 (latest)


## SG-21: After a prefix `NOT` and an operand with `IS [NOT] NULL`, `ISNULL` or `NOTNULL`, a `||` takes the whole …


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.35.0 bug


After a prefix `NOT` and an operand with `IS [NOT] NULL`, `ISNULL` or `NOTNULL`, a `||` takes the whole `NOT` as its left operand. `NOT` binds looser than `||` in DuckDB, so the text is `NOT ((b IS NULL) || 'x')`: a boolean, not a text. Without the `NOT`, `b IS NULL || 'x'` is a parse error in SQLGlot. The tree is written back without parentheses, so the difference doesn't show in the text.

Reproduction:

- ``` python
  import sqlglot
  t = sqlglot.parse_one("SELECT NOT b IS NULL || 'x'", read="duckdb").expressions[0]
  type(t).__name__, type(t.this).__name__  # ('DPipe', 'Not')
  ```

- observed: `SELECT typeof(NOT b IS NULL || '') FROM (VALUES (true)) v(b)` is BOOLEAN on DuckDB 2.0.1, and with `|| 'x'` DuckDB raises `Could not convert string 'falsex' to BOOL`.

How sverify handles it:

- The SQL lift refuses an arithmetic or text operator whose left operand is a `NOT` without parentheses (`_check_predicate_precedence`), in every dialect.

Status: Reproduces on 30.35.0 (pinned) and on 30.41.0, the latest release. A search of tobymao/sqlglot's issues and pull requests for NOT beside a concatenation found none (2026-12-31).

See: issues [\#6929](https://github.com/AlexanderNenninger/sverify/issues/6929); files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`python/tests/test_sql_lift_core.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_core.py).

Found by a search over 41,772 texts of two operators without parentheses, each run on DuckDB as written and with the parentheses of SQLGlot's tree.

- Checked 2026-12-31 against sqlglot 30.41.0, duckdb 2.0.1: the repro, on 30.35.0 (pinned) and 30.41.0


## SG-22: SQLGlot's parser joins strings that stand side by side into one `Concat`, in every dialect and whatever …


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.35.0 bug


SQLGlot's parser joins strings that stand side by side into one `Concat`, in every dialect and whatever stands between them. DuckDB, like PostgreSQL, joins them only across a line break and rejects `'a' 'b'` on one line, so `x IN ('a' 'b')`, with a forgotten comma, parses as a list of one string.

Reproduction:

- ``` python
  import sqlglot
  sqlglot.parse_one("SELECT 'a' 'b'", read='duckdb').sql('duckdb')
  # SELECT CONCAT('a', 'b')
  ```

  DuckDB 2.0.1 gives a parser error.

How sverify handles it:

- The lift compares the tokens with what the dialect joins (`sql_lift.parse._check_strings`, `Surface.joins_strings`) and refuses the others. Fabric's preamble reader writes its query back from the tree, so it looks at the tokens itself. Not caught: Ibis's `con.sql` or `t.alias(…).sql` with a [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) other than the backend's, where Ibis transpiles the text through SQLGlot before sverify sees it. Ibis runs that text too.

Status: Reproduces on 30.41.0, the latest release. A search of tobymao/sqlglot's issues found only \#7780, closed, on strings without a blank between them in BigQuery.

See: facts [duckdb-adjacent-strings](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/duckdb-facts.md#duckdb-adjacent-strings); issues [\#6937](https://github.com/AlexanderNenninger/sverify/issues/6937); files [`python/src/sverify/sql_lift/parse.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/parse.py), [`engines/duckdb/src/sverify_duckdb/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/sql.py), [`engines/fabric/src/sverify_fabric/preamble.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/src/sverify_fabric/preamble.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py), [`engines/spark/tests/test_sql_lift_spark.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_sql_lift_spark.py), [`engines/fabric/tests/test_sql_lift_tsql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/tests/test_sql_lift_tsql.py).

Found by the review of \#6934.

- Checked 2026-12-31 against sqlglot 30.41.0, duckdb 2.0.1: the repro, on 30.35.0 (pinned) and 30.41.0 (latest)


## SG-23: A column that QUALIFY names with its table outside a window, `o.a > 1`, goes to the outer `WHERE` as it is


<span class="lg-dot lg-dot-open">confirmed</span> SQLGlot 30.35.0 bug


A column that QUALIFY names with its table outside a window, `o.a > 1`, goes to the outer `WHERE` as it is. The outer query reads only the subquery `_t`, so `o` names nothing there and the query fails in every dialect that gets this form.

Reproduction:

- ``` python
  import sqlglot
  sql = 'SELECT o.a FROM t AS o QUALIFY ROW_NUMBER() OVER (ORDER BY o.b) = 1 AND o.a > 1'
  sqlglot.transpile(sql, read='duckdb', write='postgres')[0]
  # SELECT a FROM (SELECT o.a, ROW_NUMBER() OVER (ORDER BY o.b) AS _w FROM t AS o) AS _t WHERE _w = 1 AND o.a > 1
  ```

How sverify handles it:

- The SQL lift gives such a column an alias of its own in the inner select before the rewrite, and the filter reads the alias (`_name_inputs`).

Status: Reproduces on 30.35.0 (pinned) and on 30.41.0, the latest release. A search of tobymao/sqlglot's issues and pull requests for `eliminate_qualify` found none about a table's name outside a window (2027-01-01); \#8446, closed, is about a column of an output alias's name.

See: issues [\#6981](https://github.com/AlexanderNenninger/sverify/issues/6981); files [`python/src/sverify/sql_lift/relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/sql_lift/relations.py), [`python/tests/test_sql_lift_relations.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_sql_lift_relations.py).

Found by the review of a change to QUALIFY.

- Checked 2027-01-01 against sqlglot 30.41.0: the repro, on 30.35.0 (pinned) and 30.41.0


# Spark


## SP-1: `-x` of a `DECIMAL` with more than 34 significant digits rounds it to 34 digits, half to even, silently: …


<span class="lg-dot lg-dot-open">filed</span> Spark 4.3.0 bug


`-x` of a `DECIMAL` with more than 34 significant digits rounds it to 34 digits, half to even, silently: `-CAST('12345678901234567890123456789012345678' AS DECIMAL(38,0))` is -12345678901234567890123456789012350000. `abs(x)` negates a negative `x` the same way and returns a positive one unchanged. `0 - x` is exact up to a scale of 6.

At 10³⁸ - 1 the rounding reaches 10³⁸, which does not fit `DECIMAL(38,0)`, so `-x` raises `NUMERIC_VALUE_OUT_OF_RANGE` even with ANSI off. `Decimal.unary_-` (sql/api/…/types/Decimal.scala#L567-L575) builds `-decimalVal` on a Scala `BigDecimal`, which rounds to its default `MathContext.DECIMAL128` (34 digits, `HALF_EVEN`); [abs](../reference/types.Within.md#sverify.types.Within.abs) calls it for a negative value.

Reproduction:

- SELECT CAST(-a AS STRING), CAST(abs(-a) AS STRING), CAST(0 - a AS STRING) FROM VALUES (CAST('12345678901234567890123456789012345678' AS DECIMAL(38,0))) AS s(a); - -12345678901234567890123456789012350000, 12345678901234567890123456789012350000, -12345678901234567890123456789012345678 SELECT -CAST('99999999999999999999999999999999999999' AS DECIMAL(38,0)); - NUMERIC_VALUE_OUT_OF_RANGE, with spark.sql.ansi.enabled true or false

How sverify handles it:

- The Spark profile (#739) writes [negate](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.negate) of a `DECIMAL(p,s)` as `-x` up to 34 digits and as `0 - x` past them, with `0` a `DECIMAL(p,s)` too, where its type keeps the scale: up to 37 digits, or 38 at a scale of 6 or less (`SparkDialect.decimal_neg`); [abs](../reference/types.Within.md#sverify.types.Within.abs) as `CASE WHEN x < 0 THEN <that> ELSE x END`. A `DECIMAL(38,s)` with `s > 6` is refused, naming SP-1: with precision loss on (the default, which the profile requires) `0 - x` needs 39 digits and drops one of scale. `Spark.decimal_negate_sub` (engines/spark/Sverify/Spark/Shims.lean) proves the choice. The fix upstream is to negate the Java `BigDecimal` (`decimalVal.underlying.negate()`), which is exact.

Status: Reproduces on Spark 4.3.0 in both ANSI modes, interpreted and codegen. SPARK-45438 (open since 2023, Scala 2.13 builds) reports the raise for `-x` and `abs(x)` at the largest 38-digit decimal; the silent rounding of any decimal past 34 significant digits is the same cause and is not in it. Source at v4.3.0 (98bc0212): `Decimal.unary_-` still negates the Scala `BigDecimal`, whose `MathContext` is `DECIMAL128`.

See: facts [spark-decimal-negate](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-decimal-negate); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738), [\#739](https://github.com/AlexanderNenninger/sverify/issues/739); upstream <https://issues.apache.org/jira/browse/SPARK-45438>; files [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/probes.json), [`engines/spark/facts/spark-decimal-negate.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-negate.json), [`engines/spark/probes/fuzz.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/fuzz.json), [`engines/spark/src/sverify_spark/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/dialect.py), [`engines/spark/Sverify/Spark/Shims.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/Sverify/Spark/Shims.lean), [`engines/spark/tests/test_spark_decimal.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_spark_decimal.py).

Found by the Spark characterization (#738): sverify_dev.probe_spark, then a manual repro of `decimal-overflow-subtract`.

- Checked 2026-11-05 against spark 4.3.0 (pyspark 4.3.0, Java 21.0.12, Linux x86_64): probes decimal-negate-34-digits and decimal-negate-max of engines/spark/probes/probes.json, both ANSI modes, folded and codegen. Source at v4.3.0: Decimal.scala#L567-L575, arithmetic.scala#L70. JIRA search (project SPARK) for "unary minus decimal precision", "negate decimal 38", "Decimal unary\_- MathContext", "abs decimal precision loss": SPARK-45438 only.
- Checked 2026-11-05 against spark 4.3.0 (pyspark 4.3.0, Java 21.0.12, Linux x86_64): sverify_dev.spark_fuzz decimal_negate (engines/spark/probes/fuzz.json): random DECIMAL(38,0) and DECIMAL(38,10) values, ties at 34 digits among them, both ANSI modes, folded and codegen. Ties round half to even; abs of a positive value is exact.


## SP-2: `date_add(d, n)` adds the days as `Int`s with no overflow check (`DateAdd.nullSafeEval`: `start + d`), so …


<span class="lg-dot lg-dot-open">filed</span> Spark 4.3.0 bug


`date_add(d, n)` adds the days as `Int`s with no overflow check (`DateAdd.nullSafeEval`: `start + d`), so a result past 2³¹ - 1 days wraps to a valid but wrong date: `date_add(DATE'2024-01-01', 2147483647)` is `-5877587-06-21`, with ANSI on or off. Adding months, intervals to timestamps and `timestampadd` raise `DATETIME_OVERFLOW` instead.

Reproduction:

- SELECT CAST(date_add(DATE'2024-01-01', 2147483647) AS STRING); - -5877587-06-21 (spark.sql.ansi.enabled true or false)

How sverify handles it:

- The reference raises outside 0001-01-01 … 9999-12-31 (`date_range`, \#251), so the Spark profile needs a range guard on the day count before `date_add`, or computes the date from `BIGINT` days. The fix upstream is `Math.addExact` with `DATETIME_OVERFLOW`, as SPARK-59859 proposes.

Status: Reproduces on Spark 4.3.0 in both ANSI modes, interpreted and codegen. Filed upstream as SPARK-59859 (open, 2026-09-29), which describes the same wrap for `date_add`, `date_sub`, `date ± int` and `try_add`.

See: facts [spark-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-date-range); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738), [\#251](https://github.com/AlexanderNenninger/sverify/issues/251); upstream <https://issues.apache.org/jira/browse/SPARK-59859>; files [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/probes.json), [`engines/spark/facts/spark-date-range.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-date-range.json).

Found by the Spark characterization (#738): sverify_dev.probe_spark, probe date-range-far.

- Checked 2026-11-05 against spark 4.3.0 (pyspark 4.3.0, Java 21.0.12, Linux x86_64): probe date-range-far, both ANSI modes, folded and codegen. Source at v4.3.0: datetimeExpressions.scala#L524-L545. JIRA search for "date_add overflow", "date_add integer overflow": SPARK-59859 (open), and SPARK-60910 for `datediff`.


## SP-3: Adding an interval to a timestamp near the end of the microsecond range raises a bare …


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


Adding an interval to a timestamp near the end of the microsecond range raises a bare `java.lang.ArithmeticException: long overflow` with no error class or SQLSTATE, where `timestampadd` and date arithmetic raise `DATETIME_OVERFLOW`. Clients that sort errors by class (sverify's runner maps classes to issues) cannot tell it from an internal failure.

Reproduction:

- SELECT TIMESTAMP_NTZ'+294247-01-10 04:00:54.775807' + INTERVAL 1 DAY; - java.lang.ArithmeticException: long overflow (no error class), ANSI on or off SELECT timestampadd(YEAR, 300000, TIMESTAMP'9999-12-31 23:59:59'); - \[DATETIME_OVERFLOW\] Datetime operation overflow

How sverify handles it:

- No workaround needed for results: the reference raises far earlier (`date_range`, 9999-12-31), so a guarded plan never reaches it. The fix upstream is to wrap the overflow in `DATETIME_OVERFLOW` in `DateTimeUtils.timestampAddInterval`.

Status: Reproduces on Spark 4.3.0, the latest release, in both ANSI modes; main not read. No issue for the missing error class: SPARK-54836 (open) asks for the timestamp's value in the same `ArithmeticException`.

See: facts [spark-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-date-range); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738); files [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/probes.json), [`engines/spark/facts/spark-date-range.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-date-range.json).

Found by the Spark characterization (#738): sverify_dev.probe_spark, probe timestamp-overflow.

- Checked 2026-11-05 against spark 4.3.0 (pyspark 4.3.0, Java 21.0.12, Linux x86_64): probe timestamp-overflow, both ANSI modes, folded and codegen. JIRA search for "timestamp interval long overflow ArithmeticException": SPARK-54836 only.
- Checked 2026-11-07 against pyspark 4.3.0: triage: repro run on 4.3.0; ASF JIRA searched
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0 (local\[1\], ANSI on and off): `ArithmeticException: long overflow` with no condition. `DateTimeUtils.timestampAddInterval` unchanged on master. No duplicate in JIRA, PRs or GitHub issues; related: SPARK-54836 (open, asks for the value in the message).


## SP-4: An invalid constant regex (`'a' RLIKE '('`) raises `INVALID_PARAMETER_VALUE.PATTERN` on the interpreted …


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


An invalid constant regex (`'a' RLIKE '('`) raises `INVALID_PARAMETER_VALUE.PATTERN` on the interpreted path and a bare `java.util.regex.PatternSyntaxException: Unclosed group` without an error class on the codegen path, so the error a user sees depends on how the optimizer ran the query.

Reproduction:

- SET spark.sql.optimizer.excludedRules=org.apache.spark.sql.catalyst.optimizer.ConvertToLocalRelation,org.apache.spark.sql.catalyst.optimizer.ConstantFolding; SELECT s RLIKE '(' FROM VALUES ('a') AS t(s); - java.util.regex.PatternSyntaxException: Unclosed group near index 1 RESET spark.sql.optimizer.excludedRules; SELECT s RLIKE '(' FROM VALUES ('a') AS t(s); - \[INVALID_PARAMETER_VALUE.PATTERN\]

How sverify handles it:

- sverify writes constant patterns it has checked (#50), so no plan reaches it; the probe records it under spark-regex. The fix upstream is to compile the constant pattern in codegen through the same helper that wraps the error.

Status: Reproduces on Spark 4.3.0, the latest release: `INVALID_PARAMETER_VALUE.PATTERN` interpreted, a bare `PatternSyntaxException` through codegen; main not read. No upstream issue found in ASF JIRA.

See: facts [spark-regex](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-regex); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738), [\#50](https://github.com/AlexanderNenninger/sverify/issues/50); files [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/probes.json), [`engines/spark/facts/spark-regex.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-regex.json).

Found by the Spark characterization (#738): sverify_dev.probe_spark, probe string-regex-invalid.

- Checked 2026-11-05 against spark 4.3.0 (pyspark 4.3.0, Java 21.0.12, Linux x86_64): probe string-regex-invalid, both ANSI modes, folded and codegen. JIRA search for "PatternSyntaxException codegen", "rlike PatternSyntaxException", "regexp invalid pattern codegen error class": no match.
- Checked 2026-11-07 against pyspark 4.3.0: triage: repro run on 4.3.0; ASF JIRA searched
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0 with ConvertToLocalRelation and ConstantFolding excluded: bare `PatternSyntaxException` through codegen, `[INVALID_PARAMETER_VALUE.PATTERN]` otherwise. `RLike.doGenCode` unchanged on master. No duplicate; related: SPARK-41780, SPARK-57173, SPARK-59968.


## SP-5: `floor` and `ceil` of a double return `BIGINT`


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


`floor` and `ceil` of a double return `BIGINT`. Under ANSI they raise `ARITHMETIC_OVERFLOW` for ±inf and values past 64 bits, but return 0 for NaN, where `CAST(NaN AS BIGINT)` raises `CAST_OVERFLOW`. So ANSI mode turns a NaN into a plausible integer silently.

Reproduction:

- SET spark.sql.ansi.enabled=true; SELECT floor(CAST('NaN' AS DOUBLE)), ceil(CAST('NaN' AS DOUBLE)); - 0, 0 SELECT floor(CAST('Infinity' AS DOUBLE)); - \[ARITHMETIC_OVERFLOW\] SELECT CAST(CAST('NaN' AS DOUBLE) AS BIGINT); - \[CAST_OVERFLOW\]

How sverify handles it:

- Substrait's `floor` and `ceil` return the double, so the Spark profile writes them as `CAST(floor(x) AS DOUBLE)` only for finite `x` below 2⁶³ in magnitude, and passes NaN and ±inf through (`CASE WHEN isnan(x) OR abs(x) >= 9.2e18 THEN x ELSE …`). The fix upstream is to raise for NaN under ANSI as the cast does.

Status: Reproduces on Spark 4.3.0, the latest release, with ANSI on (`floor(NaN)` and `ceil(NaN)` are 0); main not read. No upstream issue found in ASF JIRA; SPARK-28135 is about large values, not NaN.

See: facts [spark-round](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-round); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738), [\#739](https://github.com/AlexanderNenninger/sverify/issues/739); files [`engines/spark/probes/probes.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/probes.json), [`engines/spark/facts/spark-round.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-round.json).

Found by the Spark characterization (#738): sverify_dev.probe_spark, probes double-floor-nan and double-floor-inf.

- Checked 2026-11-05 against spark 4.3.0 (pyspark 4.3.0, Java 21.0.12, Linux x86_64): probes double-floor-nan, double-floor-inf, double-floor-ceil, both ANSI modes, folded and codegen. Source at v4.3.0: mathExpressions.scala#L599-L660 (`Floor`, `LongType`). JIRA search for "floor NaN", "floor NaN ansi", "ceil NaN returns 0": no match.
- Checked 2026-11-07 against pyspark 4.3.0: triage: repro run on 4.3.0; ASF JIRA searched
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0 with ANSI on: `floor`/`ceil` of NaN give 0. SPARK-58052 and SPARK-58040 (4.3.0) made them raise for inf; master's `MathUtils.doubleToLong` leaves NaN at 0 deliberately. No issue about NaN.


## SP-6: `to_timestamp` of a year past the microsecond range raises a bare \`java.lang.ArithmeticException: long …


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


`to_timestamp` of a year past the microsecond range raises a bare `java.lang.ArithmeticException: long overflow` with no error class or SQLSTATE, in both ANSI modes. The parser's `extractMicros` multiplies the epoch seconds with `Math.multiplyExact`; under ANSI `parseToTimestampExact` wraps only `DateTimeException` and `ParseException` in an error class, and without ANSI `isParseError` turns only those into NULL, so the overflow escapes both.

Reproduction:

- SELECT to_timestamp('294248', 'y'); - java.lang.ArithmeticException: long overflow (no error class), ANSI on or off

How sverify handles it:

- The profile must treat the timestamp range as a precondition on parsed values or refuse the construct. The reference raises far earlier (`date_range`, 9999-12-31), so a guarded plan never reaches it. The fix upstream is to catch the `ArithmeticException` in `extractMicros` and raise `DATETIME_OVERFLOW`, or NULL under `try_to_timestamp` and without ANSI.

Status: Reproduces on Spark 4.3.0, the latest release, in both ANSI modes; main not read. No upstream issue found in ASF JIRA; related, other functions: SPARK-60073 (`try_make_timestamp`), SPARK-47571 (`date_format`).

See: facts [spark-raise-set](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-raise-set), [spark-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-date-range); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738); files [`engines/spark/facts/spark-raise-set.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-raise-set.json), [`engines/spark/facts/spark-date-range.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-date-range.json).

Found by Spark's SQL query tests at v4.3.0 (sverify_dev.spark_tests, Spark evidence session): datetime-parsing-invalid.sql.

- Checked 2026-11-05 against spark 4.3.0 golden files at v4.3.0: https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/datetime-parsing-invalid.sql.out#L2-L8 and https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/datetime-parsing-invalid.sql.out#L2-L8. Source: https://github.com/apache/spark/blob/v4.3.0/sql/api/src/main/scala/org/apache/spark/sql/catalyst/util/TimestampFormatter.scala#L315-L322 (`Math.multiplyExact`), https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/java/org/apache/spark/sql/catalyst/expressions/DateTimeExpressionUtils.java#L153-L168 and https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/datetimeExpressions.scala#L2145-L2150 (the exceptions caught).
- Checked 2026-11-07 against pyspark 4.3.0: triage: repro run on 4.3.0; ASF JIRA searched
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0, both ANSI modes; `try_to_timestamp` raises the same instead of NULL. `TimestampFormatter.extractMicros` unchanged on master. No duplicate; related: SPARK-60073, SPARK-54836.


## SP-7: `TIMESTAMP_SECONDS` of a decimal with more than six fractional digits raises a bare …


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


`TIMESTAMP_SECONDS` of a decimal with more than six fractional digits raises a bare `java.lang.ArithmeticException: Rounding necessary` with no error class or SQLSTATE, in both ANSI modes, where the same value as a double truncates to microseconds. `decimalToMicros` multiplies by 10⁶ and calls `longValueExact()`; it wraps the exception in `DATETIME_OVERFLOW` only when the value is outside the long range and rethrows it otherwise, in the interpreted and the codegen path.

Reproduction:

- SELECT TIMESTAMP_SECONDS(0.1234567); - java.lang.ArithmeticException: Rounding necessary (no error class), ANSI on or off SELECT TIMESTAMP_SECONDS(0.1234567d); - 1969-12-31 16:00:00.123456

How sverify handles it:

- The profile must treat a decimal argument's scale (at most six fractional digits, or a value that is a whole number of microseconds) as a precondition or refuse the construct. The fix upstream is to truncate or round the decimal as the double path does, or to raise a classed error.

Status: Reproduces on Spark 4.3.0, the latest release, in both ANSI modes; main not read. No upstream issue found in ASF JIRA ("Rounding necessary": none).

See: facts [spark-raise-set](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-raise-set), [spark-timestamp-precision](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-timestamp-precision); issues [\#738](https://github.com/AlexanderNenninger/sverify/issues/738); files [`engines/spark/facts/spark-raise-set.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-raise-set.json), [`engines/spark/facts/spark-timestamp-precision.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-timestamp-precision.json).

Found by Spark's SQL query tests at v4.3.0 (sverify_dev.spark_tests, Spark evidence session): timestamp.sql.

- Checked 2026-11-05 against spark 4.3.0 golden files at v4.3.0: https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L675-L681, https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/nonansi/timestamp.sql.out#L647-L653 and the double at https://github.com/apache/spark/blob/v4.3.0/sql/core/src/test/resources/sql-tests/results/timestamp.sql.out#L684-L689. Source: https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/catalyst/expressions/datetimeExpressions.scala#L944-L956 (`longValueExact`, `throw e`) and \#L983-L988 (codegen).
- Checked 2026-11-07 against pyspark 4.3.0: triage: repro run on 4.3.0; ASF JIRA searched
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0 (UTC), both ANSI modes. `decimalToMicros` on master still rethrows non-range `ArithmeticException`s; SPARK-57577 covered only the range case. No duplicate.


## SP-8: `SparkSession.createDataFrame` of a `pyarrow.Table` whose chunks include an empty one returns only the …


<span class="lg-dot lg-dot-closed">unverified</span> Spark 4.3.0 bug


`SparkSession.createDataFrame` of a `pyarrow.Table` whose chunks include an empty one returns only the rows before the empty chunk, with no error. `_create_from_arrow_table` splits the table with `to_batches` and sends the batches, empty ones included, to the JVM as one Arrow stream through `PythonSQLUtils.toDataFrame`; the rows after the empty batch do not arrive.

Reproduction:

- import pyarrow as pa from pyspark.sql import SparkSession spark = SparkSession.builder.master('local\[1\]').getOrCreate() b = lambda xs: pa.record_batch({'x': pa.array(xs, pa.int64())}) t = pa.Table.from_batches(\[b(\[1, 2, 3\]), b(\[\]), b(\[4, 5\])\]) spark.createDataFrame(t, 'x BIGINT').count() \# 3, not 5 spark.createDataFrame(t.combine_chunks(), 'x BIGINT').count() \# 5

How sverify handles it:

- `sverify_spark.engine.put_tables` combines the chunks of a table before it goes to `createDataFrame`. The fix upstream is to skip empty batches when serialising, or to read past them on the JVM side.

Status: Reproduces on pyspark 4.3.0 with pyarrow 26.0.1 (local session). Not yet checked against Spark's main, and ASF JIRA not searched.

See: issues [\#1608](https://github.com/AlexanderNenninger/sverify/issues/1608); files [`engines/spark/src/sverify_spark/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/engine.py), [`engines/spark/tests/test_spark_tie_free.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_spark_tie_free.py).

Found by A Spark run of `tests/test_touched.py::test_touched_partitions_match_a_full_recompute[1-spark]` (#1608): 31 rows of 33 reached Spark, also on a full recompute..

- Checked 2026-11-18 against pyspark 4.3.0: repro run on a local session (pyarrow 26.0.1): 3 rows, 5 after combine_chunks


## SP-9: With `spark.sql.icu.caseMappings.enabled` (the default) [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) of a non-ASCII `UTF8_BINARY` …


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


With `spark.sql.icu.caseMappings.enabled` (the default) [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower) of a non-ASCII `UTF8_BINARY` string go through `CollationAwareUTF8String.toUpperCase(UTF8String)`, documented as "using the ICU root locale rules", and call `UCharacter.toUpperCase(String)` and `toLowerCase(String)`, ICU's default-locale overloads. Under a JVM whose default locale is Turkish or Azeri, `lower('Ié')` is `ıé` and `upper('iÉ')` is `İÉ`; under Lithuanian `lower('Ì')` keeps a dot above. Executors have JVMs of their own, so the same query maps by each executor's locale. A fully ASCII string takes a byte path and is unaffected.

Reproduction:

- Start the JVM with `-Duser.language=tr`: `SELECT lower('Ié'), upper('iÉ');` gives `ıé`, `İÉ`; with `-Duser.language=en` it gives `ié`, `IÉ`. `SELECT lower(collate('Ié', 'UNICODE'))` gives `ié` under both.

How sverify handles it:

- Spark's writer emits `collate(upper(collate(x, 'UNICODE')), 'UTF8_BINARY')` (and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower)) on text not proved ASCII (D51, `spark-case-collated`), which takes the collation's locale. The fix upstream is to pass `ULocale.ROOT` as the javadoc says.

Status: Reproduces on Spark 4.3.0 (and 4.0.1); main not read. The javadoc of `CollationAwareUTF8String.toUpperCase(UTF8String)` and `toLowerCase(UTF8String)` says "using the ICU root locale rules"; the code calls `UCharacter.toUpperCase(String)`, which takes the JVM's default locale. No upstream issue searched yet.

See: facts [spark-case](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-case), [spark-case-collated](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-case-collated); files [`engines/spark/facts/spark-case.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-case.json), [`engines/spark/facts/spark-case-collated.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-case-collated.json).

Found by the D51 case-mapping probes (sverify_dev.case_tables -spark-setting).

- Checked 2026-11-18 against pyspark 4.3.0, openjdk 21.0.13: https://github.com/apache/spark/blob/v4.3.0/common/unsafe/src/main/java/org/apache/spark/sql/catalyst/util/CollationAwareUTF8String.java#L392-L443 (javadoc at L392, `UCharacter.toUpperCase(target.toValidString())` at L406); probes in engines/spark/probes/case-tables-settings.json (JVM locales tr, az, lt)
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0 under tr_TR (`ıé`, `İÉ`; the UNICODE collation gives `ié`). `CollationAwareUTF8String.java` unchanged on master. First upstream search: no duplicate in JIRA or GitHub issues; related: SPARK-58697.


## SP-10: Under ANSI, `DoubleExactNumeric.toLong` checks `Math.floor(x) <= Long.MaxValue` before `x.toLong`


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


Under ANSI, `DoubleExactNumeric.toLong` checks `Math.floor(x) <= Long.MaxValue` before `x.toLong`. `Long.MaxValue` widens to the double 2^63, so 2^63 itself passes and the JVM's `toLong` saturates it to `Long.MaxValue`. `CAST(9.223372036854775807E18D AS BIGINT)` (the literal is the double 2^63) gives 9223372036854775807 and `try_cast` gives the same, where every value outside the range raises `CAST_OVERFLOW` (or NULL for `try_cast`). The next double, 9.223372036854777E18, raises. -2^63 is in range and casts to `MIN` correctly.

Reproduction:

- ``` sql
  SET spark.sql.ansi.enabled = true;
  SELECT CAST(9.223372036854775807E18D AS BIGINT);      -- 9223372036854775807, expected CAST_OVERFLOW
  SELECT try_cast(9.223372036854775807E18D AS BIGINT);  -- 9223372036854775807, expected NULL
  SELECT CAST(9.223372036854777E18D AS BIGINT);         -- CAST_OVERFLOW
  ```

How sverify handles it:

- `SparkDialect.float_to_int` and [float_to_int_or_null](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int_or_null) guard -2^63 \<= x \< 2^63 before the native cast (ruling 290, \#2630), so the reference's raise at 2^63 stays. The fix upstream is a strict `<` against 2^63 (or `x < 0x1p63`).

Status: Reproduces on Spark 4.3.0, the latest release. No JIRA issue found (searched 2026-11-29 for the 2^63 double-to-long overflow; SPARK-60943, a resolved DECIMAL(19,0)-to-BIGINT overflow, is related).

See: facts [spark-cast-double-to-int](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-cast-double-to-int); pull requests [\#2630](https://github.com/AlexanderNenninger/sverify/pull/2630); files [`engines/spark/facts/spark-cast-double-to-int.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-cast-double-to-int.json), [`engines/spark/probes/cast_double_to_bigint_edges.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/cast_double_to_bigint_edges.py), [`engines/spark/src/sverify_spark/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/dialect.py).

Found by the upstream-bug sweep of 2026-11-29: the description of engines/spark/facts/spark-cast-double-to-int.json.

- Checked 2026-11-29 against pyspark 4.3.0, openjdk 21: the repro above on homelab, ANSI on and off, a literal and a VALUES column; https://github.com/apache/spark/blob/v4.3.0/sql/catalyst/src/main/scala/org/apache/spark/sql/types/numerics.scala#L168-L174
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0 with ANSI on, literal and column. `DoubleExactNumeric.toLong` on master still uses `<=`; `MathUtils.doubleToLong` has the right bound. No duplicate; related: SPARK-60943.


## SP-11: Spark brings two decimals of different scale to the common type `DECIMAL(i + s, s)` before a comparison


<span class="lg-dot lg-dot-open">confirmed</span> Spark 4.3.0 bug


Spark brings two decimals of different scale to the common type `DECIMAL(i + s, s)` before a comparison. Where `i + s` passes 38 it cuts the scale (`allowPrecisionLoss`), and the cast rounds the operand of the higher scale half up, so `=`, `<`, `>`, `IN`, a join key, `GREATEST` and `LEAST` compare rounded values and give wrong answers without an error. `CAST(2 AS DECIMAL(38,0)) = CAST(1.5 AS DECIMAL(38,10))` is true and `>` false; `GREATEST(CAST(1.50 AS DECIMAL(38,2)), CAST(1.5000000001 AS DECIMAL(38,10)))` is `1.50`. Where the common type fits 38 digits the comparison is exact.

Reproduction:

- ``` sql
  SELECT CAST(2 AS DECIMAL(38,0)) = CAST(1.5 AS DECIMAL(38,10)),   -- true
         CAST(2 AS DECIMAL(38,0)) > CAST(1.5 AS DECIMAL(38,10)),   -- false
         CAST(1.50 AS DECIMAL(38,2)) IN (CAST(1.5000000001 AS DECIMAL(38,10))),  -- true
         GREATEST(CAST(1.50 AS DECIMAL(38,2)), CAST(1.5000000001 AS DECIMAL(38,10)));  -- 1.50
  ```

How sverify handles it:

- The Spark writer refuses a comparison, `GREATEST` or `LEAST` whose common type has more than 38 digits (`SparkDialect.decimal_pair`, \#1484). The fix upstream is to compare the integer part and the fraction apart, or to raise where the common type does not fit.

Status: Reproduces on Spark 4.3.0, the latest release, with ANSI on and off. No JIRA issue found (searched 2026-11-29 for decimal comparisons that round past 38 digits).

See: facts [spark-decimal-compare-scale](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-decimal-compare-scale); issues [\#1484](https://github.com/AlexanderNenninger/sverify/issues/1484); files [`engines/spark/facts/spark-decimal-compare-scale.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-compare-scale.json), [`engines/spark/src/sverify_spark/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/dialect.py).

Found by the upstream-bug sweep of 2026-11-29: the description of engines/spark/facts/spark-decimal-compare-scale.json.

- Checked 2026-11-29 against pyspark 4.3.0, openjdk 21: the repro above on homelab, ANSI on and off, and a join ON a = b on the same pair (one match)
- Checked 2026-11-30 against pyspark 4.3.0, openjdk 21.0.13, spark master 3ea97c9ac3: Reproduces on 4.3.0, both ANSI modes (`=` true, `IN` true, `GREATEST` 1.50). No change to decimal coercion on master; no duplicate in JIRA, PRs or GitHub issues.


## SP-12: As a value, such as a column of the output, `x IN (SELECT k FROM u)` is FALSE where it should be NULL: for …


<span class="lg-dot lg-dot-closed">duplicate</span> Spark 4.3.0 bug


As a value, such as a column of the output, `x IN (SELECT k FROM u)` is FALSE where it should be NULL: for an `x` that matches no `k` beside a NULL `k`, and for a NULL `x` over any row. `NOT IN` is FALSE there too. An IN over a list gives NULL, and Spark's sql-ref-null-semantics says UNKNOWN.

As a conjunct of WHERE the rows are SQL's.

Reproduction:

- `SELECT a, a IN (SELECT k FROM u) AS r FROM t`, with `t.a` holding 1, 2, 3, NULL and `u.k` 1, 1, 2, NULL (pyspark 4.3.0, ANSI on): 3 and NULL give `false`; SQL gives NULL for both.

How sverify handles it:

- The Spark SQL lift reads `[NOT] IN` of a subquery in WHERE only, under AND and OR, where FALSE in place of NULL changes no row that is kept. It refuses it elsewhere (`_check_subqueries`).

Status: Covered by SPARK-60026, SPARK-58442 and SPARK-59862, all open when read on 2026-12-23. Nothing to report.

See: facts [spark-in-subquery](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-in-subquery); issues [\#3499](https://github.com/AlexanderNenninger/sverify/issues/3499); upstream <https://issues.apache.org/jira/browse/SPARK-60026>, <https://issues.apache.org/jira/browse/SPARK-58442>, <https://issues.apache.org/jira/browse/SPARK-59862>; files [`engines/spark/src/sverify_spark/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/sql.py), [`engines/spark/probes/subquery_expressions.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/subquery_expressions.py).

Found by \#3499: the probe of subqueries in expressions.

- Checked 2026-12-23 against pyspark 4.3.0: repro run on the pinned release; Spark's master not checked


## SP-13: With a column of the type void on both sides, such as `NULL AS n`, EXCEPT returns rows that the right side …


<span class="lg-dot lg-dot-closed">unverified</span> Spark 4.3.0 bug


With a column of the type void on both sides, such as `NULL AS n`, EXCEPT returns rows that the right side holds, and INTERSECT drops rows that both hold. A join on `x.n <=> y.n` matches nothing, nor does one on `NOT (x.n IS DISTINCT FROM y.n)` or on `x.n = y.n OR (x.n IS NULL AND y.n IS NULL)`, which the optimizer turns into `<=>`.

The physical plan's keys for a null-safe equality are `coalesce(n, <default>)` and `isnull(n)`. The default of a void column is NULL, so the first key is NULL, and a hash or a sort-merge join matches no NULL key.

Reproduction:

- `SELECT * FROM (SELECT a, NULL AS n FROM VALUES (1), (2) AS t(a)) EXCEPT SELECT * FROM (SELECT a, NULL AS n FROM VALUES (1), (2) AS t(a))` returns (1, NULL) and (2, NULL); no row is right. With `CAST(NULL AS INT) AS n` it returns none.

How sverify handles it:

- sverify's Spark SQL gives every NULL a type, so its runs are right. The Spark SQL lift refuses EXCEPT, INTERSECT, `<=>`, IS DISTINCT FROM, `=` and `<>` over two columns without a type ([values](../reference/sql.Dialect.md#sverify.sql.Dialect.values), `_compared`).

Status: Reproduces on 4.3.0. Not yet searched for in Spark's tracker, nor tried on its master.

See: facts [spark-void-equality](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/spark-facts.md#spark-void-equality); issues [\#5471](https://github.com/AlexanderNenninger/sverify/issues/5471); files [`engines/spark/src/sverify_spark/sql.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/sql.py), [`engines/spark/probes/void_equality.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/probes/void_equality.py).

Found by \#5471: reviewer A's comparison of set operations with Spark.

- Checked 2026-12-24 against pyspark 4.3.0: repro run on the pinned release


## SP-14: A query fails with \`java.lang.ClassCastException: cannot assign instance of …


<span class="lg-dot lg-dot-closed">unverified</span> Spark 4.3.0 bug


A query fails with `java.lang.ClassCastException: cannot assign instance of scala.collection.generic.DefaultSerializationProxy to field org.apache.spark.sql.execution.UnionExec.children`. In the failing cases a UNION ALL of small in-memory tables (LocalTableScan) is one side of a broadcast nested loop join, and the aggregate above reads no column of the union: `SELECT DISTINCT TRUE`, or `GROUP BY` a column of the other side.

With `spark.sql.adaptive.enabled` or `spark.sql.codegen.wholeStage` false, or `spark.sql.autoBroadcastJoinThreshold` at -1, the query runs. The same queries over Parquet files run too, as do those that read a column of the union.

Reproduction:

- `CREATE TEMP VIEW w AS SELECT * FROM VALUES (1L, 'B'), (-3L, 'a') AS t(k, v)`, then `SELECT DISTINCT TRUE AS c FROM (SELECT k FROM w UNION ALL SELECT k FROM w) q CROSS JOIN (SELECT 1 AS z) z` fails as above. With `spark.sql.codegen.wholeStage=false` it returns one row, true.

How sverify handles it:

- None: the run stops with Spark's error and returns no rows. The nightly fuzz names this record for such a finding.

Status: Reproduces on 4.3.0. A web search found no report of it. Spark's tracker itself wasn't searched, nor its master tried.

See: files [`python/tools/sverify_dev/fuzz_explained.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/fuzz_explained.json).

Found by The nightly fuzz of 2026-12-27, findings b6f1cfa1a8de and 096d3d13521c (seed 27502).

- Checked 2026-12-27 against pyspark 4.3.0: repro run on the pinned release


## SP-15: `SparkSession.createDataFrame` of a `pyarrow.Table` with a list or map column of zero chunks raises …


<span class="lg-dot lg-dot-closed">unverified</span> Spark 4.3.0 bug


`SparkSession.createDataFrame` of a `pyarrow.Table` with a list or map column of zero chunks raises `ArrowInvalid: cannot construct ChunkedArray from empty vector and omitted type`. `_check_arrow_array_timestamps_localize` in `pyspark/sql/pandas/types.py` rebuilds the column with `pa.chunked_array([...])` over its chunks and passes no type. An integer column of zero chunks is accepted. Such a column is ordinary Arrow: `Table.cast` of an empty list column to another element type gives one (pyarrow 26.0.1).

Reproduction:

- import pyarrow as pa from pyspark.sql import SparkSession spark = SparkSession.builder.master('local\[1\]').getOrCreate() L = pa.list\_(pa.int64()) spark.createDataFrame(pa.table({'l': pa.array(\[\], L)}), 'l ARRAY').count() \# 0 spark.createDataFrame(pa.table({'l': pa.chunked_array(\[\], L)}), 'l ARRAY').count() \# ArrowInvalid

How sverify handles it:

- `sverify_spark.engine.arrow_frame` sends a table without rows as `Schema.empty_table()`, whose columns have one empty chunk each. The fix upstream is to pass the column's type to `pa.chunked_array`.

Status: Reproduces on pyspark 4.3.0 with pyarrow 26.0.1 (local session). Not yet checked against Spark's main, and ASF JIRA not searched.

See: issues [\#6470](https://github.com/AlexanderNenninger/sverify/issues/6470); files [`engines/spark/src/sverify_spark/engine.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/engine.py), [`engines/spark/tests/test_spark_unread_columns.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/tests/test_spark_unread_columns.py).

Found by The random SQL search over untidy tables, on Spark (#6470)..

- Checked 2026-12-28 against pyspark 4.3.0: repro run on a local session (pyarrow 26.0.1): 0, then ArrowInvalid; the same for a map column, and 0 for a BIGINT column


# Substrait


## ST-13: Thirteen function test cases expect values their own inputs do not give


<span class="lg-dot lg-dot-open">filed</span> Substrait 0.106.0 to main@a4d8e00342d0 bug


Thirteen function test cases expect values their own inputs do not give. `variance` and `std_dev` (eleven cases): the sample variance of -5, -3, -1, 1, 3, 5 is 70 / 5 = 14, the cases say 15.166666666666666; the sample variance of 0, 25, 50, 75, 100 is 1562.5 and the population variance 1250, the cases say 1681.25 and 1345.0; the sample variance of 1.1 … 5.5 is 3.025, the cases say 3.03; the `std_dev` cases are the square roots of the same wrong values. `multiply(-13::i8, -10::i8) [overflow:SATURATE]` is 130, which saturates to 127, and the case says -128. `shift_left(301989888::i64, 8::i32)` is 0x12000000 \<\< 8 = 77309411328, and the case says 19791209299968, a shift by 16.

Reproduction:

- [variance.test L19-L20, L44, L52-L53](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/arithmetic/variance.test#L19-L53), [std_dev.test L19-L20, L44-L45, L52-L53](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/arithmetic/std_dev.test#L19-L53), [multiply.test L16](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/arithmetic/multiply.test#L16), [shift_left.test L8](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/arithmetic/shift_left.test#L8). DuckDB 2.0.0: `SELECT var_samp(x), var_pop(x) FROM (VALUES (0.0), (100.0), (50.0), (25.0), (75.0)) t(x)` gives `(1562.5, 1250.0)`; `SELECT var_samp(x) FROM (VALUES (-5.0), (-3.0), (-1.0), (1.0), (3.0), (5.0)) t(x)` gives `14.0`. sverify's model gives the same.

How sverify handles it:

- The cases are triaged `case` in `docs/upstream/substrait-cases.json`: they count as disagreements, and the replay fails only on a disagreement the ledger does not list.

Status: Filed as [substrait-io/substrait#1353](https://github.com/substrait-io/substrait/issues/1353) on 2026-11-30: 14 cases (the ledger's 13 plus `variance.test` L45, fp64 with `rounding:TRUNCATE`), each with the value its input gives, recomputed exactly; DuckDB 2.0.1 agrees. Checked on main 9e7fe5683e9e (v0.109.1).

See: issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/1353>; files [`python/tools/sverify_dev/substrait_cases.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/substrait_cases.py), [`docs/upstream/substrait-cases.json`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/substrait-cases.json).

Found by sverify_dev.substrait_cases, the replay of Substrait's function test cases against Profile.substrait (#444 step 4).

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the cases are the same on main
- Checked 2026-11-07 against substrait main ecb826b53abd: triage: main compared; substrait-io/substrait searched
- Checked 2026-11-30 against substrait main 9e7fe5683e9e: All cited lines unchanged on main (v0.109.1); no open PR touches the files; no duplicate.
- Checked 2026-11-30 against substrait main 9e7fe5683e9e: Report drafted and filed (substrait#1353); every cited line read on main.


## ST-14: `logb`'s YAML defines `logb(x, b) => log_{b} (x)`: the value first, the base second


<span class="lg-dot lg-dot-open">filed</span> Substrait 0.106.0 to main@a4d8e00342d0 bug


`logb`'s YAML defines `logb(x, b) => log_{b} (x)`: the value first, the base second. Four of its test cases read the base first: `logb(10::i64, 100000::i64) = 5.0`, `logb(2::fp64, 7::fp64) = 2.8073549220576041` (log₂ 7), `logb(7::fp64, 1.0::fp64) = 0` (log₇ 1) and `logb(2.34::fp64, inf::fp64) = inf`. By the YAML they are log₁₀₀₀₀₀ 10 = 0.2, log₇ 2 ≈ 0.356, log₁ 7 (a division by zero) and log\_∞ 2.34 = 0. The cases further down the file (`logb(10::fp64, -inf::fp64)`, `logb(2.0::fp64, 0.0::fp64)`) also put the value second.

Reproduction:

- [logb.test L5-L10](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/logarithmic/logb.test#L5-L10); [functions_logarithmic.yaml L152-L164](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/extensions/functions_logarithmic.yaml#L152-L164) names the arguments `x` and `base`, in that order.

How sverify handles it:

- sverify reads `logb` as the YAML defines it. The four cases are triaged `case` in `docs/upstream/substrait-cases.json`.

Status: Filed as [substrait-io/substrait#1355](https://github.com/substrait-io/substrait/issues/1355) on 2026-11-30: every case in `logb.test` passes the base first, while the YAML defines `logb(x, base)`; seven cases are wrong under the YAML's reading (L5-L7, L10 and the `on_log_zero` cases L16-L18). Checked on main 9e7fe5683e9e (v0.109.1).

See: issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/1355>; files [`python/tools/sverify_dev/substrait_cases.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/substrait_cases.py), [`docs/upstream/substrait-cases.json`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/substrait-cases.json).

Found by sverify_dev.substrait_cases, the replay of Substrait's function test cases against Profile.substrait (#444 step 4).

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the cases are the same on main
- Checked 2026-11-07 against substrait main ecb826b53abd: triage: main compared; substrait-io/substrait searched
- Checked 2026-11-30 against substrait main 9e7fe5683e9e: `logb.test` lines 5-10 unchanged on main; no duplicate or open PR.
- Checked 2026-11-30 against substrait main 9e7fe5683e9e, duckdb 2.0.1: Report drafted and filed (substrait#1355); YAML L152-L164 and every line of `logb.test` read on main; DuckDB 2.0.1 `log(2, 8)` is 3.0.


## ST-15: Forty-five test cases state an option their function's YAML does not have, or a value the option does not list


<span class="lg-dot lg-dot-open">filed</span> Substrait 0.106.0 to main@a4d8e00342d0 bug


Forty-five test cases state an option their function's YAML does not have, or a value the option does not list. `lookaround:TRUE` (`regexp_count_substring`, `regexp_match_substring`, `regexp_replace`, `regexp_string_split`, 28 cases), `spaces_only:FALSE` (`ltrim`, `rtrim`, [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), 9 cases, three written `False`) and `full_unicode:TRUE` ([upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), 2 cases) are options of no YAML. `on_domain_error:NONE` (`ln`, `log10`, `log2`, `logb`, `acosh`, 5 cases) is not a value of `on_domain_error` (`NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR); `acosh` has `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR)), and `on_division_by_zero:NAN` on `divide` of `i8` is not one of `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR). The README says a case runs only on dialects that support its options, so a consumer can run none of these. Close by: `ln(0.0::fp64) [on_log_zero:NAN]` and its three siblings expect `null`, where `NAN` names a NaN.

Reproduction:

- For example [regexp_replace.test](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/string/regexp_replace.test), [trim.test](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/string/trim.test), [upper.test](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/string/upper.test), [ln.test L12, L17](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/logarithmic/ln.test#L12-L17), [acosh.test L12](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/arithmetic/acosh.test#L12), [divide.test L11](https://github.com/substrait-io/substrait/blob/b5aeda418813f657011bb82dd1300f996525c3ae/tests/cases/arithmetic/divide.test#L11). `python -m sverify_dev.substrait_cases` lists every case.

How sverify handles it:

- The replay checks each case's options against the YAML impl its arguments select before it runs the case; a case with an option or a value the YAML does not list is a disagreement triaged `case` in `docs/upstream/substrait-cases.json`.

Status: Filed as [substrait-io/substrait#1354](https://github.com/substrait-io/substrait/issues/1354) on 2026-11-30: 45 of the 164 cases that state options, recounted on main with an independent check; the `on_log_zero:NAN = null` cases are a separate section. Checked on main 9e7fe5683e9e (v0.109.1).

See: issues [\#444](https://github.com/AlexanderNenninger/sverify/issues/444); upstream <https://github.com/substrait-io/substrait/issues/1354>; files [`python/tools/sverify_dev/substrait_cases.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/substrait_cases.py), [`docs/upstream/substrait-cases.json`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/substrait-cases.json).

Found by sverify_dev.substrait_cases, the replay of Substrait's function test cases against Profile.substrait (#444 step 4).

- Checked 2026-11-04 against substrait main@a4d8e00342d0, substrait-extensions 0.106.0: the cases are the same on main
- Checked 2026-11-07 against substrait main ecb826b53abd: triage: main compared; substrait-io/substrait searched
- Checked 2026-11-30 against substrait main 9e7fe5683e9e: The cases are unchanged on main: `lookaround`, `spaces_only` and `full_unicode` are still used and absent from `functions_string.yaml`. No duplicate.
- Checked 2026-11-30 against substrait main 9e7fe5683e9e: Report drafted and filed (substrait#1354); every cited line read on main.


## ST-19: `substrait-validator` reports a `precision_time` or `precision_timestamp` literal with an error, \`not yet …


<span class="lg-dot lg-dot-closed">duplicate</span> Substrait substrait-validator main@157c13913ac2 (Substrait 0.88.1) bug


`substrait-validator` reports a `precision_time` or `precision_timestamp` literal with an error, `not yet implemented: PrecisionTimestamp literals are not yet implemented` (code 0001), so a plan with a time or timestamp constant is never valid to it. The types themselves get a warning only. Substrait has used the precision temporal types since the plain `time` and `timestamp` were deprecated, so every plan with a timestamp constant meets it.

Reproduction:

- Export a plan that compares a timestamp column with a constant (the coverage case `time/compare with literal`: `t.filter(t.ts > ibis.timestamp("2024-01-01 00:00:00"))`) and validate it: `python -m sverify_dev.substrait_validator --only "compare with literal"`.

How sverify handles it:

- Recorded in `python/tests/substrait_validator.json`: the plans with such literals are `disagree` with this record, and the gate (`sverify_dev.substrait_validator --check`) passes on them.

Status: substrait-io/substrait-validator#608 (open) asks to implement the precision temporal types; the validator reports their literals as not implemented, at error level.

See: issues [\#862](https://github.com/AlexanderNenninger/sverify/issues/862); upstream <https://github.com/substrait-io/substrait-validator/issues/608>; files [`python/tools/sverify_dev/substrait_validator.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tools/sverify_dev/substrait_validator.py), [`python/tests/substrait_validator.json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/substrait_validator.json).

Found by sverify_dev.substrait_validator, the validation of every plan to_substrait exports (#862).

- Checked 2026-11-20 against substrait-validator main@157c13913ac2: rs/src/parse/expressions/literals.rs still reports both literals as not implemented; \#608 open
- Checked 2026-11-30 against substrait-validator main 157c13913ac2: substrait-io/substrait-validator#608 is open and names the not-implemented literals; main has no new commits. Nothing new to comment.


# delta-rs


## DL-1: `DeltaTable.history()` and `DeltaTable.alter.set_table_properties()` keep the GIL during object store requests


<span class="lg-dot lg-dot-settled">fixed upstream</span> delta-rs 1.6.6 bug fixed in 1.7.0


`DeltaTable.history()` and `DeltaTable.alter.set_table_properties()` keep the GIL during object store requests. A server in the same Python process, such as moto's `ThreadedMotoServer`, never answers, and the call hangs. `optimize.compact`, `vacuum`, `create_checkpoint`, [merge](../reference/engines.Store.md#sverify.engines.Store.merge) and `write_deltalake` release it and finish.

Reproduction:

- Start `moto.server.ThreadedMotoServer(port=5066)`, write a table to `s3://lake/t` with `AWS_ENDPOINT_URL=http://127.0.0.1:5066`, then call `DeltaTable(uri, storage_options=...).history()`: it never returns.

How sverify handles it:

- Test against moto in another process (`moto_server`). [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) reads the history for its contract, so it hangs the same way in-process. This was the compaction "hang" of the homelab example: its maintenance set table properties first (#377).

Status: Fixed in deltalake 1.7.0 (python-v1.7.0, 2026-11-22): `history()` by [\#4797](https://github.com/delta-io/delta-rs/pull/4797) and `set_table_properties()` by [\#5005](https://github.com/delta-io/delta-rs/pull/5005) (merged 2026-11-09, closing [\#4978](https://github.com/delta-io/delta-rs/issues/4978)); both commits are in the tag. On 1.7.0 the repro's calls all return at once against an in-process moto server; 1.6.6 still hangs.

See: issues [\#377](https://github.com/AlexanderNenninger/sverify/issues/377); upstream <https://github.com/delta-io/delta-rs/pull/4797>, <https://github.com/delta-io/delta-rs/issues/4978>, <https://github.com/delta-io/delta-rs/pull/5005>; files [`python/pyproject.toml`](https://github.com/AlexanderNenninger/sverify/blob/main/python/pyproject.toml), [`python/tests/test_io_delta_s3.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_delta_s3.py).

Found by \#377.

- Checked 2026-11-03 against deltalake 1.6.6: against the latest releases
- Checked 2026-11-04 against deltalake 1.6.6, moto 5.2.5, pyarrow 26.0.1: latest release; main read at dc415dc0a0, not built
- Checked 2026-11-30 against deltalake 1.7.0, moto 5.2.5, pyarrow 26.0.1: `repros/DL-1.py` on 1.7.0: history, set_table_properties, vacuum, create_checkpoint and compact all return within 0.01 s; \#4797 and \#5005's merge commits are ancestors of python-v1.7.0.


## DL-2: `DeltaTable.history()` on a table loaded at an older version (`load_as_version`) lists the latest commits, …


<span class="lg-dot lg-dot-closed">duplicate</span> delta-rs 1.6.6 bug


`DeltaTable.history()` on a table loaded at an older version (`load_as_version`) lists the latest commits, numbered as if the loaded version were the latest: after two commits, a table loaded at version 0 gives `[(0, 'WRITE'), (-1, 'WRITE')]`, where the commits are versions 1 and 0.

Reproduction:

- `write_deltalake(d, pa.table({'a': [1]}))`, `write_deltalake(d, pa.table({'a': [2]}), mode='append')`, `dt = DeltaTable(d); dt.load_as_version(0)`, then `[(c['version'], c['operation']) for c in dt.history(8)]` gives `[(0, 'WRITE'), (-1, 'WRITE')]`.

How sverify handles it:

- sverify reads the log's entries itself (`_history`), for a sink's record and for `DeltaSource.contract(version)`. `history()` also leaves out a commit without a `commitInfo` and misnumbers the ones around it, and a record under such a commit wasn't found.

Status: Covered by [delta-io/delta-rs#5167](https://github.com/delta-io/delta-rs/issues/5167) (open, filed 2026-11-30): `history()` labels entries with the wrong version when the log has commits newer than the loaded table. Reproduces on deltalake 1.7.0.

See: issues [\#5516](https://github.com/AlexanderNenninger/sverify/issues/5516); upstream <https://github.com/delta-io/delta-rs/issues/5167>; files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py), [`python/tests/test_foreign_commits.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_foreign_commits.py), [`python/tests/test_api_1_0_io.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_api_1_0_io.py).

Found by the API review's sweep (E2), tests/test_api_1_0_io.py.

- Checked 2026-11-05 against deltalake 1.6.6: latest release
- Checked 2026-11-07 against deltalake 1.6.6, delta-rs main ca279b73: triage: repro run on 1.6.6; main read; delta-io/delta-rs searched
- Checked 2026-11-30 against deltalake 1.7.0: Reproduces on 1.7.0. Covered by delta-io/delta-rs#5167 (open, filed 2026-11-30 by another user): the same case, plus commits with no commitInfo.


## DL-3: With `delta.columnMapping.mode` set to [name](../reference/io.Secret.md#sverify.io.Secret.name) or `id`, the files hold columns under their physical names …


<span class="lg-dot lg-dot-settled">fixed upstream</span> delta-rs 1.6.6 bug fixed in 1.7.0 (the pyarrow readers refuse a column-mapped table)


With `delta.columnMapping.mode` set to [name](../reference/io.Secret.md#sverify.io.Secret.name) or `id`, the files hold columns under their physical names (`col-<uuid>`). delta-rs's PyArrow readers (`to_pyarrow_table`, `to_pyarrow_dataset`) look the files' columns up by logical name, find none, and return NULL for every non-partition column without an error. `QueryBuilder().register(...).execute(...)` reads the same table correctly.

Reproduction:

- ``` python
  import pyarrow as pa, tempfile
  from deltalake import DeltaTable, QueryBuilder, write_deltalake

  d = tempfile.mkdtemp()
  write_deltalake(d, pa.table({"id": [1, 2, 3]}), configuration={"delta.columnMapping.mode": "name"})
  dt = DeltaTable(d)
  print(dt.to_pyarrow_table()["id"].to_pylist())    # [None, None, None]
  print(dt.to_pyarrow_dataset().to_table()["id"].to_pylist())  # [None, None, None]
  print(pa.table(QueryBuilder().register("t", dt).execute("select id from t").read_all())["id"].to_pylist())  # [1, 2, 3]
  ```

How sverify handles it:

- [DeltaSource](../reference/io.DeltaSource.md#sverify.io.DeltaSource) reads a column-mapped table through `QueryBuilder` (delta-rs's own reader inside the `deltalake` package, as it already does for deletion vectors), whole and not by file, and reads the file statistics by physical name. The native scan reads the files by physical name or field id. Tests: `test_a_column_mapped_table_reads_its_values_and_its_renames` and the mapped property in `python/tests/test_io_native.py`.

Status: The silent NULLs are gone in deltalake 1.7.0: the pyarrow readers refuse a column-mapped table ([delta-io/delta-rs#4927](https://github.com/delta-io/delta-rs/pull/4927)), and reading it through them is the open feature request [\#5114](https://github.com/delta-io/delta-rs/issues/5114). 1.6.6 still returns NULLs; `QueryBuilder` returns the values on both.

See: issues [\#173](https://github.com/AlexanderNenninger/sverify/issues/173); upstream <https://github.com/delta-io/delta-rs/pull/4927>, <https://github.com/delta-io/delta-rs/issues/5114>; files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py), [`python/tests/test_io_native.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_native.py).

Found by \#173.

- Checked 2026-11-18 against deltalake 1.6.6, pyarrow 26.0.1: latest release; macOS arm64
- Checked 2026-11-30 against deltalake 1.7.0: On 1.7.0 `to_pyarrow_table()` and `to_pyarrow_dataset()` raise on a column-mapped table instead of returning NULLs (delta-io/delta-rs#4927, error wording \#5096); `QueryBuilder` reads the values. Support for the read is requested in \#5114.


## DL-4: `load_cdf` checks only the commit at which the range starts


<span class="lg-dot lg-dot-closed">duplicate</span> delta-rs 1.6.6 bug


`load_cdf` checks only the commit at which the range starts. A range that starts after the commit that turned the feed off reads the following commits, written without CDF, from their add and remove actions: an append becomes inserts, and a delete becomes a delete of every row of the rewritten file plus inserts of the rows kept. Delta's protocol has a reader refuse a range with a version where CDF is off, as `load_cdf` does when the range starts at that commit.

Reproduction:

- ``` python
  from deltalake import DeltaTable, write_deltalake
  import pyarrow as pa
  on = {'delta.enableChangeDataFeed': 'true'}
  write_deltalake(d, pa.table({'id': [1, 2]}), configuration=on)                    # v0
  DeltaTable(d).alter.set_table_properties({'delta.enableChangeDataFeed': 'false'})  # v1
  write_deltalake(d, pa.table({'id': [3]}), mode='append')                          # v2
  DeltaTable(d).delete('id = 1')                                                     # v3
  DeltaTable(d).alter.set_table_properties(on)                                       # v4
  DeltaTable(d).load_cdf(starting_version=1)   # DeltaError: Change Data not enabled for version: 1
  DeltaTable(d).load_cdf(starting_version=2).read_all()
  # v2 insert 3; v3 delete 1, delete 2, insert 2: no error
  ```

How sverify handles it:

- sverify checks that every commit in the range had the feed on before it reads it (`DeltaSource._check_cdf`).

Status: Covered by [delta-io/delta-rs#4991](https://github.com/delta-io/delta-rs/issues/4991) (open): `load_cdf` reports rows from commits without CDF; open PR [\#5147](https://github.com/delta-io/delta-rs/pull/5147) says it fixes it. Reproduces on deltalake 1.7.0, the latest release (2026-11-30).

See: upstream <https://github.com/delta-io/delta-rs/issues/4991>, <https://github.com/delta-io/delta-rs/pull/5147>; files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py).

Found by the upstream-bug sweep of 2026-11-29: a docstring in python/src/sverify/io/delta.py.

- Checked 2026-11-29 against deltalake 1.6.6: the repro above; the docstring's "deletes would be missing" did not reproduce: the delete shows as whole-file changes
- Checked 2026-11-30 against deltalake 1.7.0: Reproduces on 1.7.0. delta-io/delta-rs#4991 is open and PR \#5147 (open) says it fixes it; nothing new to comment.


## DL-5: `DeltaTable.is_deltatable` never returns for a `uc://catalog.schema.table` URI with a reachable Unity …


<span class="lg-dot lg-dot-closed">unverified</span> delta-rs 1.6.6 bug


`DeltaTable.is_deltatable` never returns for a `uc://catalog.schema.table` URI with a reachable Unity Catalog, where `DeltaTable(uri)` returns or raises.

Reproduction:

- `DeltaTable.is_deltatable('uc://cat.sch.tbl', storage_options={'unity_workspace_url': …, 'unity_access_token': …})` hangs; `DeltaTable(...)` with the same options returns.

How sverify handles it:

- [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) calls `DeltaTable()` for a catalog URI and catches the error (`io/delta.py`); the catalog test stubs the hang.

Status: Seen on deltalake 1.6.6 against a Unity Catalog server (#451). In this sweep, with no catalog server and no credentials, `is_deltatable('uc://…')` returned an error at once, so the hang needs a reachable catalog.

See: issues [\#451](https://github.com/AlexanderNenninger/sverify/issues/451); files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py), [`python/tests/test_io_delta_catalog.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_delta_catalog.py).

Found by the upstream-bug sweep of 2026-11-29: a comment in python/src/sverify/io/delta.py (#451).

- Checked 2026-11-29 against deltalake 1.6.6: without a catalog: DeltaError at once (no hang)


## DL-6: `DeltaTable.alter.add_constraint` stores a decimal literal in a CHECK constraint as its unscaled integer: …


<span class="lg-dot lg-dot-open">confirmed</span> delta-rs 1.6.6 bug


`DeltaTable.alter.add_constraint` stores a decimal literal in a CHECK constraint as its unscaled integer: `price >= 1.50` on a decimal(12, 2) column is stored as `price >= '150'::decimal(12, 2)`, so the table refuses 2.00 and accepts 150.00. `1.5`, `1.50e0` and `CAST('1.50' AS DECIMAL(12,2))` are stored the same way; on a bigint column `p >= 1.50` is stored as `p >= 1`. Double columns are stored correctly.

Reproduction:

- `write_deltalake(p, pa.table({'price': pa.array([Decimal('2.00')], pa.decimal128(12, 2))}))`, then `DeltaTable(p).alter.add_constraint({'c': 'price >= 1.50'})` raises 'Check or Invariant (price \>= 1.50) violated by value in row: \[1 rows failed validation check\]'; on an empty table it succeeds and `metadata().configuration['delta.constraints.c']` is `price >= '150'::decimal(12, 2)`.

How sverify handles it:

- [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) adds the constraints it would write to an empty scratch table first and reads them back; a constraint delta-rs stores as another condition is refused with [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) before any row is written (`_refuse_misread` in `io/delta.py`).

Status: Reproduced on deltalake 1.6.6, the release sverify pins on 2026-12-09; the duplicate search is left to the upstream-report pass.

See: issues [\#3122](https://github.com/AlexanderNenninger/sverify/issues/3122); files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py), [`python/tests/test_io_engine_sinks.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_engine_sinks.py).

Found by fixing \#3122, from the table-constraints corpus (#3118).

- Checked 2026-12-09 against deltalake 1.6.6: decimal(12, 2) and decimal(18, 3) columns, literals 1.50, 1.5, 1.50e0 and CAST: all stored unscaled; double columns correct


## DL-7: Where `DeltaTable.get_add_actions` lists a file with a deletion vector before one without, …


<span class="lg-dot lg-dot-open">confirmed</span> delta-rs 1.7.0 bug


Where `DeltaTable.get_add_actions` lists a file with a deletion vector before one without, `get_add_actions(flatten=True)` raises `TypeError: Invalid argument error: Column 'deletion_vector.storageType' is declared as non-nullable but contains null values`. The latest commit's files come first, so that is the state after a DELETE by Spark on one of several files. Where the file without a vector is listed first, the call works. `get_add_actions()` without `flatten` lists both tables, and so does 1.6.6 in both ways.

Reproduction:

- Take a table whose one file got a deletion vector at v2, written by Spark 4.0.1 with Delta 4.0.0 (sverify's `python/tests/data/delta_deletion_vectors`, copied to `p`), and append a second file with `write_deltalake(p, pa.table({'id': [5], 'customer': ['eve'], 'amount': [7]}).cast(pa.schema(DeltaTable(p).schema().to_arrow())), mode='append')`. `DeltaTable(p).get_add_actions(flatten=True)` works. Then swap the log entries of v2 and v3, so that the DELETE comes last, and the same call raises.

How sverify handles it:

- sverify lists the files unflattened, leaves out the vectors, which it reads from `deletion_vectors()`, and flattens the rest itself (`_add_actions` in `io/delta.py`).

Status: Reproduced on deltalake 1.7.0; right on 1.6.6. A search of delta-io/delta-rs's issues for the message on 2026-12-24 found nothing; the full duplicate search is left to the upstream-report pass.

See: issues [\#5528](https://github.com/AlexanderNenninger/sverify/issues/5528); files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py), [`python/tests/test_io_delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_io_delta.py).

Found by reviewer B on \#5527.

- Checked 2026-12-24 against deltalake 1.7.0: raises
- Checked 2026-12-24 against deltalake 1.6.6: lists the table both ways


## DL-8: `DeltaTable.alter.add_constraint` rewrites a CHECK constraint and leaves parentheses out, so the table …


<span class="lg-dot lg-dot-open">confirmed</span> delta-rs 1.6.6 bug


`DeltaTable.alter.add_constraint` rewrites a CHECK constraint and leaves parentheses out, so the table holds another condition. `q = (p IS NOT DISTINCT FROM r)` is stored as `q = r IS NOT DISTINCT FROM p`, which reads `(q = r) IS NOT DISTINCT FROM p`; `(NOT q) <= p` is stored as `NOT q <= p`, which reads `NOT (q <= p)`. The table then accepts rows that break the condition and refuses rows that hold. `(q = p) IS NOT DISTINCT FROM r` and `(p AND q) IS NOT DISTINCT FROM q` keep theirs.

Reproduction:

- ``` python
  import deltalake, pyarrow as pa
  s = pa.schema([('q', pa.bool_()), ('p', pa.bool_())])
  deltalake.write_deltalake('t', pa.table([[], []], schema=s))
  deltalake.DeltaTable('t').alter.add_constraint({'c': '(NOT q) <= p'})
  print(deltalake.DeltaTable('t').metadata().configuration)  # 'NOT q <= p'
  # q false, p true: NOT false is true, and true <= true holds. The table refuses the row.
  deltalake.write_deltalake('t', pa.table([[False], [True]], schema=s), mode='append')
  ```

How sverify handles it:

- As for DL-6: [DeltaSink](../reference/io.DeltaSink.md#sverify.io.DeltaSink) adds the constraints to an empty scratch table first and reads them back, and refuses one that delta-rs stores as another condition before any row is written (`_refuse_misread` in `io/delta.py`).

Status: Reproduced on deltalake 1.6.6, the release sverify pins on 2026-12-31, and on 1.7.0; the duplicate search is left to the upstream-report pass.

See: issues [\#6786](https://github.com/AlexanderNenninger/sverify/issues/6786); files [`python/src/sverify/io/delta.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/io/delta.py), [`python/tests/test_condition_parentheses.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_condition_parentheses.py).

Found by the restart tests for \#6786.

- Checked 2026-12-31 against deltalake 1.6.6: ten conditions over nullable booleans and integers, four rows each: four stored as another condition, two not planned (a boolean compared with a boolean expression of integers)
- Checked 2026-12-31 against deltalake 1.7.0: ten conditions over nullable booleans and integers, four rows each: four stored as another condition, two not planned (a boolean compared with a boolean expression of integers)
