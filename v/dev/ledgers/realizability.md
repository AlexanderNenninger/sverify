# Realizability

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

For each engine and each option of the catalogue, how a plan verified under the portable semantics runs there: `obligations reference E` of [core-semantics.md](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#obligations-option-by-option), computed from the portable profile's choices and tools and the engine's choices and observation rows (`SubstraitLean/Obligations.lean`). A row is per option, or per function group where a profile chooses by group.

- native: the engine's behaviour is one the portable semantics allows.
- shim: the translation writes the shim first, at its cost: a written argument, an expression per row or group, or a sort.
- observed: the same as a result the portable semantics allows up to an observation (D18), such as rows as a multiset; a postcondition that observes more needs the row's shim, or the plan is refused there.
- observed (tolerance): within the plan's float bound (#85) of a result the portable semantics allows, a tolerance being an observation of doubles.
- precondition: the engine differs only where the portable semantics raises, so a plan verified never to raise never reaches the difference; where the precondition is checked on the data, its guard stays.
- not characterized: outside the prototype slice; the engine's profile allows every behaviour of the core there.

"Stated … not native" lists the behaviours a plan may state for a Substrait option, other than the default, that the engine does not give as it is.

Evidence is the Lean theorem a row rests on, or the facts and tests that record what the engine does. A row's level is `proof` where a Lean lemma about the engine covers it (its trusted model rests on the facts it cites), else the strongest check among its facts (`docs` \< [source](../reference/io.Sink.md#sverify.io.Sink.source) \< `engine_test` \< `probe` \< `fuzz`), and [missing](../reference/engines.Store.md#sverify.engines.Store.missing) where no fact records the engine's behaviour; `Choice.le_sound` relates the tables only. The shim count per engine is D9's measure of few shims.


# Summary

| Engine | Version | Sound by | Under | Shims | native | observed | observed (tolerance) | precondition | refused | not characterized | Refused functions |
|----|----|----|----|----|----|----|----|----|----|----|----|
| DuckDB | 2.0.0 | `Engine.duckdb_sound` | `Engine.NoRaiseSide` | 13 | 39 | 1 | 4 | 14 | 0 | 10 | 0 |
| Polars | 2.2.0 | `Engine.polars_sound` | `Engine.PolarsSide` | 17 | 27 | 1 | 6 | 18 | 4 | 12 | 5 |
| Spark | 4.3.0 | `Engine.spark_sound` | `Engine.SparkSide` | 13 | 39 | 1 | 7 | 12 | 6 | 10 | 0 |

Rows per evidence level:

| Engine | proof | fuzz | probe | engine_test | source | docs | missing |
|--------|-------|------|-------|-------------|--------|------|---------|
| DuckDB | 38    | 4    | 30    | 0           | 0      | 0    | 11      |
| Polars | 52    | 1    | 26    | 0           | 0      | 0    | 12      |
| Spark  | 38    | 27   | 13    | 0           | 0      | 0    | 12      |


# Shims

| Engine | Shim | Cost | Options |
|----|----|----|----|
| DuckDB | `integer power as checked products` | expression | int.pow: `on_domain_error`, int.pow: `overflow` |
| DuckDB | `MIN % -1 written out` | expression | `min_mod_neg_one` |
| DuckDB | `log(b, x) domain guard` | expression | fp.log: `on_domain_error` |
| DuckDB | [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt) | expression | `list_null_order` |
| DuckDB | [nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through) | expression | agg.var: `stat_algo`, agg.var: `stat_degenerate` |
| DuckDB | `corr_degenerate_null` | expression | agg.stat: `stat_degenerate` |
| DuckDB | [int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg) | expression | `avg_int_result` |
| DuckDB | `quantile_guard` | expression | `quantile_interp` |
| DuckDB | `null_order` | argument | `null_order` |
| DuckDB | `ORDER BY the keys` | sort | `clustered` |
| DuckDB | `trunc before the cast` | expression | cast.num: [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) |
| DuckDB | `agg_nulls` | expression | agg.first: `agg_nulls` |
| DuckDB | `collect_nulls_empty` | expression | agg.list: `agg_nulls` |
| Polars | `int_mod_trunc` | expression | `division_type`, dec.mod: `division_type`, int.mod: `division_type` |
| Polars | `int_div_trunc` | expression | int.div: `division_type` |
| Polars | `decimal_round_half_away` | expression | `decimal_rescale` |
| Polars | `decimal_div_half_away` | expression | dec.div: `decimal_rescale` |
| Polars | `round_half_away` | argument | fp.round: `rounding` |
| Polars | `exact_division` | expression | fp.div: `rounding` |
| Polars | `max_nan_greatest` | expression | agg.order: `nan_order` |
| Polars | `substring from the slice` | expression | `substring_range`, `zero_start`, str.sub: `string_positions` |
| Polars | `corr_degenerate_null` | expression | `stat_algo`, agg.stat: `stat_degenerate` |
| Polars | `avg_int_declared` | expression | `avg_int_result` |
| Polars | `quantile_guard` | sort | `quantile_interp` |
| Polars | `null_order` | argument | `null_order` |
| Polars | `sort on the keys` | sort | `clustered` |
| Polars | `sum_empty_null` | expression | `empty_group_aggregates` |
| Polars | `collect_nulls_empty` | expression | agg.list: `agg_nulls`, agg.list: `empty_group_aggregates` |
| Polars | `agg_nulls` | expression | agg.first: `agg_nulls` |
| Polars | `strpos from the split` | expression | str.match: `string_positions` |
| Spark | `decimal_negate_sub` | expression | dec.arith: `overflow` |
| Spark | `int_sum_decimal` | expression | agg.isum: `overflow` |
| Spark | `integer power as checked products` | expression | int.pow: `on_domain_error`, int.pow: `overflow` |
| Spark | [decimal_cast](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_cast) | expression | cast.dec: `decimal_rescale` |
| Spark | `log(b, x) domain guard` | expression | fp.log: `on_domain_error` |
| Spark | `substr_from_one` | expression | `zero_start` |
| Spark | `int_avg_decimal` | expression | `avg_int_result` |
| Spark | `quantile_guard` | sort | `quantile_interp` |
| Spark | `writer_sort` | sort | agg.first: `tie_pick`, agg.list: `tie_order` |
| Spark | `null_order` | argument | `null_order` |
| Spark | `sort on the keys` | sort | `clustered` |
| Spark | `collect_nulls_empty` | expression | agg.list: `empty_group_aggregates` |
| Spark | `agg_nulls` | expression | agg.first: `agg_nulls` |


# DuckDB 2.0.0

13 shims (1 argument, 11 expression, 1 sort). Its run is proved sound by `Engine.duckdb_sound`, under `Engine.NoRaiseSide`.

| Group | Option | Portable tool | Portable | DuckDB | Case | Level | Evidence |
|----|----|----|----|----|----|----|----|
| every | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Lowering.duckdb_exact`; [duckdb-R1](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1.json), [duckdb-R15-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-arith.json), [duckdb-R1-min](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1-min.json), [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json) |
| int.arith | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `SILENT`, `SATURATE`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R1](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1.json), [duckdb-R15-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-arith.json), [duckdb-R1-min](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1-min.json), [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json) |
| int.pow | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `integer power as checked products` (expression) | probe | tested: [duckdb-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-pow.json) |
| dec.arith | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | probe | tested: [duckdb-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-arith.json), [duckdb-decimal-compare-scale](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-compare-scale.json) |
| agg.isum | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | probe | tested: [duckdb-R6](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R6.json) |
| every | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `NULL`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [duckdb-R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json), [duckdb-R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json), [duckdb-R4](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R4.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json) |
| fp.div | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `IEEE` | precondition: no divisor is 0; stated `NULL`, `LIMIT`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R5](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R5.json), [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json) |
| fp.mod | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `IEEE` | precondition: no divisor is 0; stated `NULL`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [duckdb-R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json), [duckdb-R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json), [duckdb-R4](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R4.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json) |
| dec.mod | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `NULL`: not native | probe | tested: [duckdb-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-modulus.json) |
| every | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [duckdb-R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json), [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json) |
| int.div | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native; stated `FLOOR`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [duckdb-R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json), [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json) |
| int.mod | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native; stated `FLOOR`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [duckdb-R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json), [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json) |
| fp.mod | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native; stated `FLOOR`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [duckdb-R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json), [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json) |
| dec.mod | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native | probe | tested: [duckdb-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-modulus.json) |
| every | `min_mod_neg_one` | choose | `ZERO` | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `ZERO` | shim `MIN % -1 written out` (expression) | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json), [duckdb-int-modulus-min-neg-one](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-modulus-min-neg-one.json) |
| every | `shift_range` | raise | `DROP_BITS` | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `ZERO`, `DROP_BITS` | not characterized | missing |  |
| every | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN`, `TRUNCATE` | not characterized | missing |  |
| dec.arith | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO` | native | probe | tested: [duckdb-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-arith.json) |
| cast.dec | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO` | native | probe | tested: [duckdb-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-arith.json) |
| every | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | native | probe | tested: [duckdb-float-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-ieee.json), [duckdb-ieee-arith-macos-arm64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ieee-arith-macos-arm64.json), [duckdb-ieee-arith-linux-x86-64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ieee-arith-linux-x86-64.json), [duckdb-R15-elementary](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-elementary.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json), [duckdb-stat-arg-types](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-stat-arg-types.json), [duckdb-ulp-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ulp-arith.json), [duckdb-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ulp-libm.json) |
| fp.round | `rounding` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO` | native | probe | tested: [duckdb-R15-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-round.json), [duckdb-round-digits-3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-round-digits-3.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json), [duckdb-ulp-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ulp-round.json), [duckdb-round-even](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-round-even.json) |
| agg.fsum | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.epsilon_sum_cr`; [duckdb-float-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-ieee.json), [duckdb-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-double.json), [duckdb-avg-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-double.json), [duckdb-float-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-sum-order.json), [duckdb-window-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-window-sum-order.json) |
| every | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: every argument is in its function's domain | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-math-domain.json), [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json) |
| fp.div | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: every argument is in its function's domain | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-math-domain.json), [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json) |
| int.div | `on_domain_error` | raise | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-math-domain.json), [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json) |
| int.pow | `on_domain_error` | raise | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `integer power as checked products` (expression) | probe | tested: [duckdb-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-pow.json) |
| fp.atan2 | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | precondition: every argument is in its function's domain | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-div-domain.json), [duckdb-R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-math-domain.json), [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json) |
| fp.log | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | shim `log(b, x) domain guard` (expression) | probe | tested: [duckdb-R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-math-domain.json), [duckdb-float-math-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-math-double.json) |
| every | `on_log_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `MINUS_INFINITY`, `NULL` | not characterized | missing |  |
| every | `nan_creation` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: no operation makes a NaN of non-NaN values (∞ − ∞, 0 · ∞, ∞ / ∞, \#257) | proof | proved `Rel.duckdb_shim_sound`; [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [duckdb-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nonfinite-aggregates.json), [duckdb-R4](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R4.json), [duckdb-float-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-sum-order.json) |
| fp.div | `nan_creation` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: no operation makes a NaN of non-NaN values (∞ − ∞, 0 · ∞, ∞ / ∞, \#257) | proof | proved `Rel.duckdb_shim_sound`; [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [duckdb-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nonfinite-aggregates.json), [duckdb-R4](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R4.json), [duckdb-float-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-sum-order.json) |
| every | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | probe | tested: [duckdb-R14](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R14.json), [duckdb-float-signs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-signs.json), [duckdb-minmax-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-minmax-zero-sign.json), [duckdb-float-round-floor-fp32](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-round-floor-fp32.json), [duckdb-signbit](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-signbit.json) |
| rel.sort | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | probe | tested: [duckdb-R14](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R14.json) |
| every | `round_zero_sign` | open | `ANY` | `IEEE` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-round.json), [duckdb-round-digits-3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-round-digits-3.json), [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json), [duckdb-float-round-floor-fp32](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-round-floor-fp32.json) |
| fp.atan2 | `round_zero_sign` | open | `ANY` | `ANY` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-R15-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-round.json), [duckdb-round-digits-3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-round-digits-3.json), [duckdb-R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json), [duckdb-float-round-floor-fp32](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-round-floor-fp32.json) |
| every | `pow_one_inf` | choose | `ONE` | `ONE` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-pow-one-inf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-pow-one-inf.json), [duckdb-float-round-floor-fp32](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-round-floor-fp32.json) |
| every | `nan_equality` | choose | `NAN_IS_NAN` | `NAN_IS_NAN` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-nan-equality](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nan-equality.json), [duckdb-nan-is-null](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nan-is-null.json) |
| every | `nan_order` | choose | `GREATEST` | `GREATEST` | native | fuzz | tested: [duckdb-arg-min-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-arg-min-nulls.json), [duckdb-nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nan-order.json), [duckdb-quantile-disc](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-quantile-disc.json) |
| rel.sort | `nan_order` | choose | `GREATEST` | `GREATEST` | native | fuzz | tested: [duckdb-nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nan-order.json) |
| every | `nan_kind` | choose | `ONE_NAN` | `IEEE` | observed: up to zeros canon | probe | tested: [duckdb-signbit](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-signbit.json), [duckdb-float-signs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-signs.json) |
| every | `negative_start` | choose | `WRAP_FROM_END` | `WRAP_FROM_END` | native; stated `LEFT_OF_BEGINNING`: not native | proof | proved `Lowering.duckdb_exact`; [duckdb-R13](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R13.json) |
| every | `zero_start` | choose | `LEFT_OF_BEGINNING` | `LEFT_OF_BEGINNING` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-R13](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R13.json) |
| every | `substring_range` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Lowering.duckdb_exact`; [duckdb-substring-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-substring-range.json) |
| every | `non_ascii_text` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: text is ASCII (without a vertical tab for a regular expression's class) (#1506) | probe | tested: [duckdb-ascii](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-ascii.json), [duckdb-text-past-ascii](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-text-past-ascii.json), [duckdb-R15-regexp](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-regexp.json) |
| every | `case_mapping` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | not characterized | missing |  |
| every | `case_sensitivity` | choose | `CASE_SENSITIVE` | `CASE_SENSITIVE` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-string-match-case](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-string-match-case.json) |
| every | `char_set` | choose | `UTF8` | `UTF8`, `ASCII_ONLY` | not characterized | missing |  |
| every | `null_handling` | choose | `ACCEPT_NULLS` | none | not characterized | missing |  |
| str.concat | `null_handling` | choose | `ACCEPT_NULLS` | `ACCEPT_NULLS` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-null-concat](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-null-concat.json) |
| every | `date_range` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: dates and timestamps stay in 0001-01-01 … 9999-12-31 (#251) | probe | tested: [duckdb-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-date-range.json) |
| every | `time_interval_months` | raise | none | `DROP_MONTHS`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | not characterized | missing |  |
| every | `list_null_order` | choose | `NULL` | `GREATEST` | shim [list_lt](../reference/sql.Dialect.md#sverify.sql.Dialect.list_lt) (expression) | probe | tested: [duckdb-R11](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R11.json) |
| agg.order | `list_null_order` | choose | `GREATEST` | `GREATEST` | native | probe | tested: [duckdb-R11](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R11.json) |
| rel.sort | `list_null_order` | choose | `GREATEST` | `GREATEST` | native | probe | tested: [duckdb-R11](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R11.json) |
| every | `sum_order` | choose | `EXACT` | `ANY`, `SCALED_CONSTANT` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.epsilon_sum_cr`; [duckdb-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-double.json), [duckdb-avg-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-double.json), [duckdb-R7](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R7.json), [duckdb-float-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-sum-order.json), [duckdb-window-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-window-sum-order.json) |
| every | `stat_algo` | choose | `EXACT` | `WELFORD_CHAN` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.core_cov_chan`; [duckdb-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-stddev.json), [duckdb-covar](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-covar.json), [duckdb-covar-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-covar-zero-sign.json), [duckdb-corr](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-corr.json), [duckdb-stat-arg-types](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-stat-arg-types.json) |
| agg.var | `stat_algo` | choose | `EXACT` | `WELFORD_CHAN` | shim [nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through) (expression) | proof | proved `Stat.nanGuard_varStat`; [duckdb-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-stddev.json), [duckdb-var-pop-one-value](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-pop-one-value.json), [duckdb-stat-arg-types](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-stat-arg-types.json) |
| every | `window_sum_algo` | choose | `RECOMPUTE` | `TREE`, `RUNNING_ADD`, `RECOMPUTE` | observed: within the plan's bound | probe | tested: [duckdb-window-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-window-sum-order.json) |
| every | `stat_degenerate` | choose | `NULL` | `NULL` | native | missing | proved `Choice.le_sound` |
| agg.stat | `stat_degenerate` | choose | `NULL` | `NULL`, `NAN` | shim `corr_degenerate_null` (expression) | probe | tested: [duckdb-corr](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-corr.json), [duckdb-stat-degenerate-pairs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-stat-degenerate-pairs.json), [duckdb-stat-arg-types](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-stat-arg-types.json) |
| agg.var | `stat_degenerate` | choose | `NULL` | `NULL` | shim [nan_through](../reference/sql.Dialect.md#sverify.sql.Dialect.nan_through) (expression) | proof | proved `Stat.nanGuard_varStat`; [duckdb-var-distribution](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-distribution.json), [duckdb-var-pop-one-value](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-pop-one-value.json), [duckdb-stat-arg-types](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-stat-arg-types.json) |
| every | `avg_int_result` | choose | `DECLARED_TYPE` | `FP64` | shim [int_avg](../reference/sql.Dialect.md#sverify.sql.Dialect.int_avg) (expression) | proof | proved `Shim.avg_trunc`; [duckdb-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-int.json), `../engines/duckdb/tests/test_duckdb_int_avg.py::test_the_integer_mean_is_the_references`, [duckdb-avg-int-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-int-rendering.json) |
| every | `quantile_interp` | open | `BETWEEN` | `LINEAR` | shim `quantile_guard` (expression) | probe | tested: [duckdb-quantile-cont-interpolation](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-quantile-cont-interpolation.json), `tests/test_duckdb_quantile_900.py::test_the_whole_positions_the_double_misses_give_the_model_value`, `tests/test_duckdb_quantile_900.py::test_a_random_group_stays_between_the_neighbours` |
| every | `tie_pick` | open | `ANY_ROW` | `FIRST_READ` | native | probe | tested: [duckdb-mode-ties](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-mode-ties.json), [duckdb-arg-min-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-arg-min-nulls.json) |
| every | `tie_order` | open | `ANY` | `ANY` | native | probe | tested: [duckdb-sort-ties](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sort-ties.json), [duckdb-mode-ties](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-mode-ties.json) |
| every | `null_order` | choose | `NULLS_LAST` | `NULLS_LAST` | shim `null_order` (argument) | proof | proved `Shim.null_order`; [duckdb-F2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-F2.json), [duckdb-window-frame](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-window-frame.json) |
| every | `clustered` | open | `ADJACENT` | `ADJACENT` | shim `ORDER BY the keys` (sort) | proof | proved `Rel.duckdb_refines`; [duckdb-clustered](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-clustered.json) |
| every | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE`, `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN` | not characterized | missing |  |
| cast.num | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TIE_TO_EVEN`, `TIE_AWAY_FROM_ZERO` | shim `trunc before the cast` (expression) | proof | proved `Lowering.duckdb_exact`; [duckdb-R9](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R9.json), [duckdb-decimal-trunc](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-trunc.json) |
| fp.round | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | probe | tested: [duckdb-float-round-floor-fp32](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-round-floor-fp32.json) |
| fp.floor | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | probe | tested: [duckdb-float-round-floor-fp32](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-float-round-floor-fp32.json) |
| every | `cast_failure` | raise | `THROW_EXCEPTION` | `THROW_EXCEPTION`, `RETURN_NULL` | not characterized | missing |  |
| every | `distribution` | choose | `SAMPLE` | `SAMPLE` | native | probe | tested: [duckdb-var-distribution](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-distribution.json) |
| every | `empty_group_aggregates` | choose | `NULL` | `NULL` | native | probe | tested: [duckdb-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-double.json), [duckdb-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-int.json) |
| every | `agg_nulls` | choose | `SKIP` | none | not characterized | missing |  |
| agg.first | `agg_nulls` | choose | `SKIP` | `KEEP` | shim `agg_nulls` (expression) | proof | proved `Rel.AllowedI.aggShims`; `../engines/duckdb/tests/test_duckdb_first_nulls.py::test_first_and_last_skip_nulls`, `../engines/duckdb/tests/test_duckdb_window_first_nulls.py::test_first_and_last_skip_nulls`, [duckdb-first-last-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-first-last-rendering.json), [duckdb-agg-keeps-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-agg-keeps-nulls.json) |
| agg.list | `agg_nulls` | choose | `SKIP` | `KEEP` | shim `collect_nulls_empty` (expression) | proof | proved `Rel.AllowedI.aggShims`; `../engines/duckdb/tests/test_duckdb_first_nulls.py::test_filtered_measures_and_lists_skip_nulls`, [duckdb-collect-empty](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-collect-empty.json), [duckdb-agg-keeps-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-agg-keeps-nulls.json) |
| every | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | fuzz | tested: [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json) |
| fp.div | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | fuzz | tested: [duckdb-R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json) |
| agg.fsum | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.sum_unexplained`; [duckdb-sum-partial-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-partial-overflow.json), [duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json) |
| agg.var | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | probe | tested: [duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json) |
| agg.stat | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | probe | tested: [duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json) |
| every | `string_positions` | choose | `ONE_BASED_CHARS` | `ONE_BASED_CHARS` | native | proof | proved `Lowering.duckdb_exact`; [duckdb-string-match-case](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-string-match-case.json), [duckdb-R13](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R13.json) |


# Polars 2.2.0

17 shims (2 argument, 13 expression, 2 sort). Its run is proved sound by `Engine.polars_sound`, under `Engine.PolarsSide`.

| Group | Option | Portable tool | Portable | Polars | Case | Level | Evidence |
|----|----|----|----|----|----|----|----|
| every | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `SILENT` | precondition: every result fits its declared width: proved from the inferred bounds (#244), or a SUM's checked on the data (#316) | proof | proved `Rel.polars_sound`; [polars-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-arith.json), [polars-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [polars-int-abs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-abs.json), [polars-int-mod-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-mod-overflow.json) |
| int.arith | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `SILENT` | precondition: every result fits its declared width: proved from the inferred bounds (#244), or a SUM's checked on the data (#316); stated `SATURATE`: not native | proof | proved `Rel.polars_sound`; [polars-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-arith.json), [polars-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [polars-int-abs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-abs.json), [polars-int-mod-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-mod-overflow.json) |
| dec.arith | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | probe | tested: [polars-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json) |
| agg.isum | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `SILENT` | precondition: every result fits its declared width: proved from the inferred bounds (#244), or a SUM's checked on the data (#316) | proof | proved `Polars.sum_leaves_i64`; [polars-sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-int.json), [polars-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json) |
| every | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NULL` | precondition: no divisor is 0 | proof | proved `Rel.polars_sound`; [polars-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [polars-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json), [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json) |
| fp.div | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `IEEE` | precondition: no divisor is 0; stated `NULL`, `LIMIT`: not native | proof | proved `Rel.polars_sound`; [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json) |
| fp.mod | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `IEEE` | precondition: no divisor is 0; stated `NULL`: not native | proof | proved `Rel.polars_sound`; [polars-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json), [polars-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json), [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json) |
| dec.mod | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `NULL`: not native | proof | proved `Rel.polars_sound`; [polars-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-modulus.json) |
| every | `division_type` | choose | `TRUNCATE` | `FLOOR` | shim `int_mod_trunc` (expression) | proof | proved `Lowering.polars_exact`; [polars-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json) |
| int.div | `division_type` | choose | `TRUNCATE` | `FLOOR` | shim `int_div_trunc` (expression) | proof | proved `Lowering.polars_exact`; [polars-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-divide.json) |
| int.mod | `division_type` | choose | `TRUNCATE` | `FLOOR` | shim `int_mod_trunc` (expression) | proof | proved `Lowering.polars_exact`; [polars-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json) |
| fp.mod | `division_type` | choose | `TRUNCATE` | `FLOOR` | refused | probe | tested: [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json), [polars-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-scalar-divisor.json), [polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json), [polars-materialized-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-materialized-divisor.json) |
| dec.mod | `division_type` | choose | `TRUNCATE` | `FLOOR` | shim `int_mod_trunc` (expression) | proof | proved `Lowering.polars_exact`; [polars-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-modulus.json) |
| every | `min_mod_neg_one` | choose | `ZERO` | `ZERO` | native | proof | proved `Rel.polars_sound`; [polars-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-modulus.json) |
| every | `shift_range` | raise | `DROP_BITS` | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `ZERO`, `DROP_BITS` | not characterized | missing |  |
| every | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_TO_EVEN` | shim `decimal_round_half_away` (expression) | proof | proved `Polars.decimal_round_half_away`; [polars-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json), [polars-decimal-casts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-casts.json) |
| dec.div | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_TO_EVEN` | shim `decimal_div_half_away` (expression) | proof | proved `Polars.decimal_div_half_away`; [polars-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-arith.json) |
| every | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | native | proof | proved `Lowering.polars_exact`; [polars-fp-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-fp-ieee.json), [polars-ieee-arith-macos-arm64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ieee-arith-macos-arm64.json), [polars-ieee-arith-linux-x86-64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ieee-arith-linux-x86-64.json), [polars-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-elem-rounding.json), [polars-ulp-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-arith.json), [polars-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-libm.json), [polars-var-std-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-std-streaming.json) |
| fp.round | `rounding` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_TO_EVEN` | shim `round_half_away` (argument) | proof | proved `Polars.round_half_away`; [polars-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round.json), [polars-round-digits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round-digits.json), [polars-ulp-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-round.json) |
| fp.div | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN`, `RECIPROCAL` | shim `exact_division` (expression) | probe | tested: [polars-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-scalar-divisor.json), [polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json), [polars-materialized-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-materialized-divisor.json), [polars-exact-division](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exact-division.json), [polars-fp-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-fp-ieee.json), [polars-ieee-arith-linux-x86-64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ieee-arith-linux-x86-64.json), [polars-ieee-arith-macos-arm64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ieee-arith-macos-arm64.json), [polars-ulp-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-arith.json) |
| agg.fsum | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.epsilon_sum_cr`; [polars-fp-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-fp-ieee.json), [polars-sum-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-float-streaming.json), [polars-mean-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-mean-float-streaming.json) |
| fp.pow | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | probe | tested: [polars-ulp-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-arith.json), [polars-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-elem-rounding.json), [polars-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-libm.json) |
| fp.log | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | probe | tested: [polars-log-base](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-log-base.json), [polars-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ulp-libm.json) |
| every | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: every argument is in its function's domain | proof | proved `Rel.polars_sound`; [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-div-domain.json), [polars-int-pow-exponent](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-pow-exponent.json), [polars-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json) |
| fp.div | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: every argument is in its function's domain | proof | proved `Rel.polars_sound`; [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-div-domain.json), [polars-int-pow-exponent](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-pow-exponent.json), [polars-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json) |
| int.div | `on_domain_error` | raise | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Rel.polars_sound`; [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-div-domain.json), [polars-int-pow-exponent](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-pow-exponent.json), [polars-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json) |
| int.pow | `on_domain_error` | raise | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Rel.polars_sound`; [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-div-domain.json), [polars-int-pow-exponent](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-pow-exponent.json), [polars-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json) |
| fp.atan2 | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | precondition: every argument is in its function's domain | proof | proved `Rel.polars_sound`; [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-int-div-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-div-domain.json), [polars-int-pow-exponent](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-pow-exponent.json), [polars-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-math-domain.json) |
| every | `on_log_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `MINUS_INFINITY`, `NULL` | not characterized | missing |  |
| every | `nan_creation` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: no operation makes a NaN of non-NaN values (∞ − ∞, 0 · ∞, ∞ / ∞, \#257) | proof | proved `Rel.polars_sound`; [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json), [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json), [polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json) |
| fp.div | `nan_creation` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: no operation makes a NaN of non-NaN values (∞ − ∞, 0 · ∞, ∞ / ∞, \#257) | proof | proved `Rel.polars_sound`; [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json), [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json), [polars-double-scalar-divisor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-scalar-divisor.json) |
| every | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | probe | tested: [polars-zero-sign-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-sign-streaming.json), [polars-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-order.json), [polars-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-modulus.json), [polars-float-round-floor-elem](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-float-round-floor-elem.json) |
| rel.keys | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | probe | tested: [polars-join-float-keys](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-join-float-keys.json), [polars-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-order.json) |
| rel.sort | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | probe | tested: [polars-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-order.json) |
| agg.order | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | proof | proved `Polars.min_ignore_nan`; [polars-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-order.json), [polars-min-max-zero](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-min-max-zero.json) |
| fp.arith | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | probe | tested: [polars-zero-sign-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-sign-streaming.json), [polars-zero-add](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-zero-add.json) |
| every | `round_zero_sign` | open | `ANY` | `IEEE` | native | proof | proved `Lowering.polars_exact`; [polars-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round.json), [polars-round-digits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round-digits.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-float-round-floor-elem](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-float-round-floor-elem.json) |
| fp.atan2 | `round_zero_sign` | open | `ANY` | `ANY` | native | proof | proved `Lowering.polars_exact`; [polars-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round.json), [polars-round-digits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-round-digits.json), [polars-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-atan2.json), [polars-float-round-floor-elem](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-float-round-floor-elem.json) |
| every | `pow_one_inf` | choose | `ONE` | `ONE` | native | proof | proved `Lowering.polars_exact`; [polars-pow-one-inf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-pow-one-inf.json), [polars-float-round-floor-elem](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-float-round-floor-elem.json) |
| every | `nan_equality` | choose | `NAN_IS_NAN` | `NAN_IS_NAN` | native | probe | tested: [polars-nan-equality](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-equality.json), [polars-nan-is-null](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-is-null.json) |
| every | `nan_order` | choose | `GREATEST` | `GREATEST` | native | probe | tested: [polars-nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-order.json), [polars-min-max-nan](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-min-max-nan.json), [polars-nan-is-null](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-is-null.json) |
| agg.order | `nan_order` | choose | `GREATEST` | `IGNORED` | shim `max_nan_greatest` (expression) | proof | proved `Polars.max_nan_greatest`; [polars-min-max-nan](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-min-max-nan.json) |
| rel.sort | `nan_order` | choose | `GREATEST` | `GREATEST` | native | probe | tested: [polars-nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-order.json) |
| every | `nan_kind` | choose | `ONE_NAN` | `IEEE` | observed: up to zeros canon | probe | tested: [polars-nan-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nan-sign.json), [polars-literal-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-literal-sign.json) |
| every | `negative_start` | choose | `WRAP_FROM_END` | `WRAP_FROM_END` | native; stated `LEFT_OF_BEGINNING`: not native | proof | proved `Lowering.polars_exact`; [polars-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-substring.json) |
| every | `zero_start` | choose | `LEFT_OF_BEGINNING` | `LEFT_OF_BEGINNING` | shim `substring from the slice` (expression) | proof | proved `Polars.substrWrap_agree`; [polars-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-substring.json) |
| every | `substring_range` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | shim `substring from the slice` (expression) | proof | proved `Polars.substrWrap_agree`; [polars-substring-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-substring-range.json) |
| every | `non_ascii_text` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: text is ASCII (without a vertical tab for a regular expression's class) (#1506) | probe | tested: [polars-reverse](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-reverse.json), [polars-regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-regex.json), [polars-string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json), [polars-ilike-past-ascii](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-ilike-past-ascii.json) |
| every | `case_mapping` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | not characterized | missing |  |
| every | `case_sensitivity` | choose | `CASE_SENSITIVE` | `CASE_SENSITIVE` | native | proof | proved `Lowering.polars_exact`; [polars-match-functions](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-match-functions.json) |
| every | `char_set` | choose | `UTF8` | `UTF8`, `ASCII_ONLY` | not characterized | missing |  |
| every | `null_handling` | choose | `ACCEPT_NULLS` | none | not characterized | missing |  |
| str.concat | `null_handling` | choose | `ACCEPT_NULLS` | `ACCEPT_NULLS` | native | proof | proved `Lowering.polars_exact`; [polars-concat](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-concat.json) |
| every | `date_range` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: dates and timestamps stay in 0001-01-01 … 9999-12-31 (#251) | probe | tested: [polars-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-date-range.json) |
| every | `time_interval_months` | raise | none | `DROP_MONTHS`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | not characterized | missing |  |
| every | `list_null_order` | choose | `NULL` | `NULL`, `GREATEST`, `LEAST` | not characterized | missing |  |
| agg.order | `list_null_order` | choose | `GREATEST` | `LEAST` | refused | probe | tested: [polars-list-order-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-list-order-2.json) |
| rel.sort | `list_null_order` | choose | `GREATEST` | `LEAST` | refused | probe | tested: [polars-list-order-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-list-order-2.json) |
| list.order | `list_null_order` | choose | `NULL` | `LEAST` | refused | probe | tested: [polars-list-order-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-list-order-2.json) |
| every | `sum_order` | choose | `EXACT` | `SEQUENTIAL`, `ANY` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.epsilon_sum_cr`; [polars-sum-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-float-streaming.json), [polars-mean-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-mean-float-streaming.json) |
| every | `stat_algo` | choose | `EXACT` | `SCHUBERT_GERTZ` | shim `corr_degenerate_null` (expression) | proof | proved `FloatBounds.StdModel.core_cov_polars`; [polars-var-std-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-std-streaming.json), [polars-cov](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-cov.json), [polars-cov-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-cov-zero-sign.json), [polars-corr-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr-2.json), [polars-var-bound](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-bound.json), [polars-corr-degenerate-ungrouped](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr-degenerate-ungrouped.json) |
| agg.var | `stat_algo` | choose | `EXACT` | `SCHUBERT_GERTZ` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.core_var_polars`; [polars-var-std-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-std-streaming.json), [polars-var-bound](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-bound.json), [polars-var-pop-one-nan-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-pop-one-nan-2.json) |
| every | `window_sum_algo` | choose | `RECOMPUTE` | `RUNNING_ADD`, `TREE` | observed: within the plan's bound | probe | tested: [polars-window-agg](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-window-agg.json), [polars-cum-sum-float-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-cum-sum-float-2.json), [polars-fp-ieee](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-fp-ieee.json) |
| every | `stat_degenerate` | choose | `NULL` | `NULL`, `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | not characterized | missing |  |
| agg.var | `stat_degenerate` | choose | `NULL` | `NULL` | native | probe | tested: [polars-var-std-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-std-streaming.json), [polars-var-pop-one-nan-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-pop-one-nan-2.json) |
| agg.stat | `stat_degenerate` | choose | `NULL` | `NULL`, `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `corr_degenerate_null` (expression) | probe | tested: [polars-corr-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr-2.json), [polars-corr-degenerate-ungrouped](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-corr-degenerate-ungrouped.json), [polars-stat-degenerate-pairs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-stat-degenerate-pairs.json) |
| every | `avg_int_result` | choose | `DECLARED_TYPE` | `FP64` | shim `avg_int_declared` (expression) | proof | proved `Polars.avg_int_declared`; [polars-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-avg-int.json), [polars-avg-int-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-avg-int-rendering.json) |
| every | `quantile_interp` | open | `BETWEEN` | `LINEAR_DIFF` | shim `quantile_guard` (sort) | fuzz | tested: [polars-quantile](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-quantile.json), `tests/test_aggregate.py::test_a_continuous_quantiles_neighbours_are_the_references` |
| every | `tie_pick` | open | `ANY_ROW` | `FIRST_READ` | native | probe | tested: [polars-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-first-last.json), [polars-arg-min-max](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-arg-min-max.json) |
| every | `tie_order` | open | `ANY` | `ANY` | native | proof | proved `Polars.tie_order`; [polars-sort-stability-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sort-stability-streaming.json), [polars-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-first-last.json), [polars-rank](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-rank.json), [polars-window-values](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-window-values.json) |
| every | `null_order` | choose | `NULLS_LAST` | `NULLS_FIRST` | shim `null_order` (argument) | proof | proved `Shim.null_order`; [polars-null-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-null-order.json) |
| every | `clustered` | open | `ADJACENT` | `ADJACENT` | shim `sort on the keys` (sort) | probe | tested: [polars-clustered](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-clustered.json) |
| every | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE`, `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN` | not characterized | missing |  |
| cast.num | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | proof | proved `Rel.polars_sound`; [polars-cast-double-to-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-cast-double-to-int.json) |
| fp.round | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | probe | tested: [polars-float-round-floor-elem](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-float-round-floor-elem.json) |
| fp.floor | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | probe | tested: [polars-float-round-floor-elem](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-float-round-floor-elem.json) |
| every | `cast_failure` | raise | `THROW_EXCEPTION` | `THROW_EXCEPTION`, `RETURN_NULL` | not characterized | missing |  |
| every | `distribution` | choose | `SAMPLE` | `SAMPLE` | native | probe | tested: [polars-var-std-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-var-std-streaming.json) |
| every | `empty_group_aggregates` | choose | `NULL` | `ZERO` | shim `sum_empty_null` (expression) | proof | proved `Rel.AllowedI.aggShims`; [polars-sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-int.json), [polars-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-avg-int.json), [polars-mean-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-mean-float-streaming.json), [polars-sum-float-streaming](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-float-streaming.json) |
| agg.list | `empty_group_aggregates` | choose | `NULL` | `ZERO` | shim `collect_nulls_empty` (expression) | proof | proved `Rel.AllowedI.aggShims`; [polars-collect-empty](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-collect-empty.json) |
| every | `agg_nulls` | choose | `SKIP` | none | not characterized | missing |  |
| agg.first | `agg_nulls` | choose | `SKIP` | `KEEP` | shim `agg_nulls` (expression) | proof | proved `Rel.AllowedI.aggShims`; [polars-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-first-last.json) |
| agg.list | `agg_nulls` | choose | `SKIP` | `KEEP` | shim `collect_nulls_empty` (expression) | proof | proved `Rel.AllowedI.aggShims`; [polars-collect-empty](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-collect-empty.json) |
| every | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.makes_infinite`; [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json), [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-exact-division](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exact-division.json), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json) |
| fp.div | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.makes_infinite`; [polars-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-arith.json), [polars-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-double-divide.json), [polars-exact-division](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exact-division.json), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json) |
| agg.fsum | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.sum_unexplained`; [polars-sum-partial-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-partial-overflow.json), [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json) |
| agg.var | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Polars.agg_makes_infinite`; [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json) |
| agg.stat | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Polars.agg_makes_infinite`; [polars-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-nonfinite-aggregates.json) |
| every | `string_positions` | choose | `ONE_BASED_CHARS` | none | not characterized | missing |  |
| str.sub | `string_positions` | choose | `ONE_BASED_CHARS` | `ZERO_BASED_CHARS` | shim `substring from the slice` (expression) | proof | proved `Polars.substrWrap_agree`; [polars-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-substring.json) |
| str.match | `string_positions` | choose | `ONE_BASED_CHARS` | `ZERO_BASED_CHARS` | shim `strpos from the split` (expression) | proof | proved `Polars.strpos_agree`; [polars-strpos-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-strpos-2.json), [polars-split-first](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-split-first.json) |

Refused on Polars, with no expression there:

- `md5` ([polars-string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json))
- `sha256` ([polars-string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json))
- `levenshtein` ([polars-string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json))
- [like](../reference/sql.Dialect.md#sverify.sql.Dialect.like) ([polars-string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json))
- [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike) ([polars-string-functions-missing](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-string-functions-missing.json))


# Spark 4.3.0

13 shims (1 argument, 9 expression, 3 sort). Its run is proved sound by `Engine.spark_sound`, under `Engine.SparkSide`.

| Group | Option | Portable tool | Portable | Spark | Case | Level | Evidence |
|----|----|----|----|----|----|----|----|
| every | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Rel.spark_sound`; [spark-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-arith.json), [spark-int-abs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-abs.json), [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json), [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| int.arith | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `SILENT`, `SATURATE`: not native | proof | proved `Rel.spark_sound`; [spark-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-arith.json), [spark-int-abs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-abs.json), [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json), [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| dec.arith | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `decimal_negate_sub` (expression) | proof | proved `Spark.decimal_negate_sub`; [spark-decimal-negate](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-negate.json), [spark-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-arith.json) |
| agg.isum | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `int_sum_decimal` (expression) | proof | proved `Spark.partial_sums_fit`; [spark-sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-int.json), [spark-exec-parallel](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-exec-parallel.json) |
| int.div | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Rel.spark_sound`; [spark-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json) |
| int.pow | `overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `integer power as checked products` (expression) | fuzz | tested: [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| every | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `NULL`: not native | proof | proved `Rel.spark_sound_or_raises`; [spark-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json), [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json), [spark-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-modulus.json) |
| fp.div | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `IEEE`, `NULL`, `LIMIT`: not native | proof | proved `Rel.spark_sound_or_raises`; [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json) |
| dec.mod | `on_division_by_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native; stated `NULL`: not native | proof | proved `Rel.spark_sound_or_raises`; [spark-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-modulus.json) |
| every | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native | proof | proved `Rel.spark_sound`; [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json), [spark-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-modulus.json) |
| int.div | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native; stated `FLOOR`: not native | proof | proved `Rel.spark_sound`; [spark-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json) |
| int.mod | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native; stated `FLOOR`: not native | proof | proved `Rel.spark_sound`; [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json) |
| fp.mod | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native; stated `FLOOR`: not native | proof | proved `Rel.spark_sound`; [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json), [spark-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-modulus.json) |
| dec.mod | `division_type` | choose | `TRUNCATE` | `TRUNCATE` | native | proof | proved `Rel.spark_sound`; [spark-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-modulus.json) |
| every | `min_mod_neg_one` | choose | `ZERO` | `ZERO` | native | proof | proved `Rel.spark_sound`; [spark-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-modulus.json) |
| every | `shift_range` | raise | `DROP_BITS` | `DROP_BITS` | native | missing | proved `Choice.le_sound` |
| every | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO` | native | probe | tested: [spark-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-arith.json), [spark-decimal-compare-scale](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-compare-scale.json) |
| cast.dec | `decimal_rescale` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN`, `TRUNCATE` | shim [decimal_cast](../reference/sql.Dialect.md#sverify.sql.Dialect.decimal_cast) (expression) | probe | tested: [spark-double-to-decimal](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-to-decimal.json), [spark-decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-decimal-arith.json) |
| every | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | native | proof | proved `Rel.spark_sound`; [spark-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-ieee-arith-linux-x86-64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-ieee-arith-linux-x86-64.json), [spark-ieee-arith-macos-arm64](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-ieee-arith-macos-arm64.json), [spark-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-var-stddev.json) |
| fp.round | `rounding` | choose | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO` | native | fuzz | tested: [spark-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-round.json) |
| fp.atan2 | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | refused | fuzz | tested: [spark-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-elem-rounding.json) |
| fp.pow | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | refused | fuzz | tested: [spark-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-elem-rounding.json) |
| fp.elem | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | fuzz | tested: [spark-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-elem-rounding.json), [spark-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-ulp-libm.json) |
| fp.log | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | fuzz | tested: [spark-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-elem-rounding.json), [spark-ulp-libm](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-ulp-libm.json) |
| agg.fsum | `rounding` | choose | `TIE_TO_EVEN` | `TIE_TO_EVEN` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.epsilon_sum_cr`; [spark-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json), [spark-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-double.json), [spark-avg-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-avg-double.json) |
| every | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL` | precondition: every argument is in its function's domain | proof | proved `Rel.spark_sound`; [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json), [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| fp.div | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL` | precondition: every argument is in its function's domain | proof | proved `Rel.spark_sound`; [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json), [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| int.div | `on_domain_error` | raise | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | native | proof | proved `Rel.spark_sound`; [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-divide.json), [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| int.pow | `on_domain_error` | raise | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | shim `integer power as checked products` (expression) | fuzz | tested: [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json) |
| fp.log | `on_domain_error` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, `NULL` | shim `log(b, x) domain guard` (expression) | fuzz | tested: [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json) |
| every | `on_log_zero` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `MINUS_INFINITY`, `NULL` | not characterized | missing |  |
| every | `nan_creation` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: no operation makes a NaN of non-NaN values (∞ − ∞, 0 · ∞, ∞ / ∞, \#257) | proof | proved `Rel.spark_sound`; [spark-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json), [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-modulus.json) |
| fp.div | `nan_creation` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` | precondition: no operation makes a NaN of non-NaN values (∞ − ∞, 0 · ∞, ∞ / ∞, \#257) | proof | proved `Rel.spark_sound`; [spark-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json), [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-modulus.json) |
| every | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | fuzz | tested: [spark-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-sign.json), [spark-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-order.json), [spark-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-modulus.json), [spark-float-power-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-power-atan2.json), [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json) |
| rel.keys | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | fuzz | tested: [spark-float-keys](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-keys.json), [spark-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-order.json) |
| rel.sort | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | fuzz | tested: [spark-zero-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-order.json) |
| fp.elem | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | native | proof | proved `Rel.spark_sound`; [spark-unary-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-unary-zero-sign.json) |
| fp.atan2 | `zero_sign` | choose | `ONE_ZERO` | `ONE_ZERO` | refused | fuzz | tested: [spark-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-sign.json), [spark-float-power-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-power-atan2.json), [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json) |
| every | `round_zero_sign` | open | `ANY` | `POSITIVE` | native | proof | proved `Rel.spark_sound`; [spark-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-round.json), [spark-floor-ceil-bigint](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-floor-ceil-bigint.json), [spark-float-round-floor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-round-floor.json) |
| fp.atan2 | `round_zero_sign` | open | `ANY` | `POSITIVE` | refused | fuzz | tested: [spark-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-sign.json), [spark-float-power-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-power-atan2.json) |
| every | `pow_one_inf` | choose | `ONE` | `NAN` | refused | fuzz | tested: [spark-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json), [spark-elem-rounding](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-elem-rounding.json), [spark-float-power-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-power-atan2.json) |
| every | `nan_equality` | choose | `NAN_IS_NAN` | `NAN_IS_NAN` | native | probe | tested: [spark-nan-equality](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nan-equality.json), [spark-nan-is-null](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nan-is-null.json) |
| every | `nan_order` | choose | `GREATEST` | `GREATEST` | native | probe | tested: [spark-nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nan-order.json), [spark-nan-is-null](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nan-is-null.json) |
| rel.sort | `nan_order` | choose | `GREATEST` | `GREATEST` | native | probe | tested: [spark-nan-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nan-order.json) |
| every | `nan_kind` | choose | `ONE_NAN` | `IEEE` | observed: up to zeros canon | fuzz | tested: [spark-nan-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nan-sign.json), [spark-literal-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-literal-sign.json), [spark-negated-nan-literal](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-negated-nan-literal.json) |
| every | `negative_start` | choose | `WRAP_FROM_END` | `WRAP_FROM_END` | native; stated `LEFT_OF_BEGINNING`: not native | fuzz | tested: [spark-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-substring.json) |
| every | `zero_start` | choose | `LEFT_OF_BEGINNING` | `AS_FIRST` | shim `substr_from_one` (expression) | proof | proved `Shim.substr_from_one`; [spark-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-substring.json) |
| every | `substring_range` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: every substring offset is in \[-2³², 2³²) (#336) | fuzz | tested: [spark-substring-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-substring-range.json) |
| every | `non_ascii_text` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: text is ASCII (without a vertical tab for a regular expression's class) (#1506) | fuzz | tested: [spark-string-plain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-string-plain.json), [spark-regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-regex.json), [spark-ilike-past-ascii](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-ilike-past-ascii.json) |
| every | `case_mapping` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | not characterized | missing |  |
| every | `case_sensitivity` | choose | `CASE_SENSITIVE` | `CASE_SENSITIVE` | native | proof | proved `Rel.spark_sound`; [spark-match-functions](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-match-functions.json) |
| every | `char_set` | choose | `UTF8` | `UTF8`, `ASCII_ONLY` | not characterized | missing |  |
| every | `null_handling` | choose | `ACCEPT_NULLS` | none | not characterized | missing |  |
| str.concat | `null_handling` | choose | `ACCEPT_NULLS` | `ACCEPT_NULLS` | native | proof | proved `Lowering.spark_exact_except`; [spark-concat](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-concat.json) |
| every | `date_range` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `COMPUTE` | precondition: dates and timestamps stay in 0001-01-01 … 9999-12-31 (#251) | fuzz | tested: [spark-date-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-date-range.json) |
| every | `time_interval_months` | raise | none | `DROP_MONTHS`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | not characterized | missing |  |
| every | `list_null_order` | choose | `NULL` | `NULL`, `GREATEST`, `LEAST` | not characterized | missing |  |
| agg.order | `list_null_order` | choose | `GREATEST` | `NULL`, `GREATEST`, `LEAST` | not characterized | missing |  |
| rel.sort | `list_null_order` | choose | `GREATEST` | `LEAST` | refused | fuzz | tested: [spark-list-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-list-order.json) |
| every | `sum_order` | choose | `EXACT` | `ANY` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.epsilon_sum_cr`; [spark-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-double.json), [spark-avg-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-avg-double.json) |
| every | `stat_algo` | choose | `EXACT` | `WELFORD_CHAN` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.core_cov_spark`; [spark-covar](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-covar.json), [spark-covar-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-covar-zero-sign.json), [spark-corr](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-corr.json), [spark-stat-merge-depth](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-stat-merge-depth.json) |
| agg.var | `stat_algo` | choose | `EXACT` | `WELFORD_CHAN` | observed: within the plan's bound | proof | proved `FloatBounds.StdModel.core_var_spark`; [spark-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-var-stddev.json), [spark-var-pop-one-nan](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-var-pop-one-nan.json) |
| every | `window_sum_algo` | choose | `RECOMPUTE` | `RECOMPUTE`, `RUNNING_ADD`, `TREE` | observed: within the plan's bound | probe | tested: [spark-window-agg](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-window-agg.json) |
| every | `stat_degenerate` | choose | `NULL` | `NULL` | native | missing | proved `Choice.le_sound` |
| agg.var | `stat_degenerate` | choose | `NULL` | `NULL` | native | fuzz | tested: [spark-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-var-stddev.json), [spark-var-pop-one-nan](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-var-pop-one-nan.json) |
| agg.stat | `stat_degenerate` | choose | `NULL` | `NULL` | native | fuzz | tested: [spark-corr](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-corr.json), [spark-stat-degenerate-pairs](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-stat-degenerate-pairs.json), [spark-corr-underflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-corr-underflow.json) |
| every | `avg_int_result` | choose | `DECLARED_TYPE` | `FP64` | shim `int_avg_decimal` (expression) | proof | proved `Shim.avg_trunc`; [spark-avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-avg-int.json) |
| every | `quantile_interp` | open | `BETWEEN` | `LINEAR_DIFF` | shim `quantile_guard` (sort) | fuzz | tested: [spark-quantile](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-quantile.json), `tests/test_aggregate.py::test_a_continuous_quantiles_neighbours_are_the_references` |
| every | `tie_pick` | open | `ANY_ROW` | `ANY_ROW` | native | probe | tested: [spark-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-first-last.json) |
| agg.first | `tie_pick` | open | `ANY_ROW` | `ANY_ROW` | shim `writer_sort` (sort) | probe | tested: [spark-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-first-last.json), [spark-sorted-pick-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sorted-pick-rendering.json) |
| every | `tie_order` | open | `ANY` | `ANY` | native | probe | tested: [spark-sort-stability](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sort-stability.json), [spark-window-values](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-window-values.json), [spark-rank](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-rank.json), [spark-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-first-last.json), [spark-string-agg](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-string-agg.json) |
| agg.list | `tie_order` | open | `ANY` | `ANY` | shim `writer_sort` (sort) | probe | tested: [spark-sort-stability](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sort-stability.json), [spark-window-values](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-window-values.json), [spark-sorted-pick-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sorted-pick-rendering.json), [spark-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-first-last.json) |
| every | `null_order` | choose | `NULLS_LAST` | `NULLS_FIRST` | shim `null_order` (argument) | proof | proved `Shim.null_order`; [spark-null-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-null-order.json) |
| every | `clustered` | open | `ADJACENT` | `ADJACENT` | shim `sort on the keys` (sort) | probe | tested: [spark-clustered](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-clustered.json) |
| every | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE`, `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN` | not characterized | missing |  |
| cast.num | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | proof | proved `Rel.spark_sound`; [spark-cast-double-to-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-cast-double-to-int.json) |
| fp.round | [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) | choose | `TRUNCATE` | `TRUNCATE` | native | probe | tested: [spark-float-round-floor](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-float-round-floor.json) |
| every | `cast_failure` | raise | `THROW_EXCEPTION` | `THROW_EXCEPTION`, `RETURN_NULL` | not characterized | missing |  |
| every | `distribution` | choose | `SAMPLE` | `SAMPLE` | native | fuzz | tested: [spark-var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-var-stddev.json) |
| every | `empty_group_aggregates` | choose | `NULL` | `NULL` | native | fuzz | tested: [spark-sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-int.json), [spark-sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-double.json) |
| agg.list | `empty_group_aggregates` | choose | `NULL` | `ZERO` | shim `collect_nulls_empty` (expression) | proof | proved `Rel.AllowedI.aggShims`; [spark-collect-empty](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-collect-empty.json) |
| every | `agg_nulls` | choose | `SKIP` | none | not characterized | missing |  |
| agg.first | `agg_nulls` | choose | `SKIP` | `KEEP` | shim `agg_nulls` (expression) | proof | proved `Rel.AllowedI.aggShims`; [spark-first-last](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-first-last.json), [spark-first-last-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-first-last-rendering.json) |
| agg.list | `agg_nulls` | choose | `SKIP` | `SKIP` | native | probe | tested: [spark-collect-empty](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-collect-empty.json) |
| every | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.makes_infinite`; [spark-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json) |
| fp.div | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.makes_infinite`; [spark-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-arith.json), [spark-double-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-double-divide.json), [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json) |
| agg.fsum | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | proof | proved `Shim.sum_unexplained`; [spark-sum-partial-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-sum-partial-overflow.json), [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json) |
| agg.var | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | fuzz | tested: [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json) |
| agg.stat | `float_overflow` | raise | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `INFINITY` | precondition: no finite double operation overflows to ±∞: proved from the bounds, or checked on the data (#575) | fuzz | tested: [spark-nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-nonfinite-aggregates.json) |
| every | `string_positions` | choose | `ONE_BASED_CHARS` | `ONE_BASED_CHARS` | native | proof | proved `Rel.spark_sound`; [spark-strpos](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-strpos.json), [spark-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-substring.json) |
