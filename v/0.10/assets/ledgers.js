// The ledger pages' controls (`scripts/ci/docs_pages.py` writes this file into each of them):
// the entries table's filter, facets, sorting and pages, the facts pages' area tables and fact
// panel, and the coverage page's area tabs. Without it every page shows all of its rows.
(() => {
  "use strict";

  const PAGE = 50;
  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

  // The fixed navbar's bottom edge, so a sticky header stays under it.
  function stickyTop() {
    const header = document.getElementById("quarto-header");
    if (!header) return;
    let queued = false;
    const update = () => {
      queued = false;
      const bottom = Math.max(0, header.getBoundingClientRect().bottom);
      document.body.style.setProperty("--lg-top", `${bottom}px`);
    };
    const queue = () => {
      if (!queued) {
        queued = true;
        requestAnimationFrame(update);
      }
    };
    addEventListener("scroll", queue, { passive: true });
    addEventListener("resize", queue);
    update();
  }

  const cellKey = (row, i) => {
    const c = row.cells[i];
    return c ? (c.dataset.sort ?? c.textContent.trim()) : "";
  };

  // Turns each column head into a sort button; `onSort(column, dir)` reorders the rows.
  function sortable(table, onSort) {
    const heads = Array.from(table.tHead.rows[0].cells);
    const buttons = heads.map((th, i) => {
      const button = document.createElement("button");
      button.type = "button";
      button.append(...th.childNodes);
      th.append(button);
      button.addEventListener("click", () => {
        const dir = th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
        onSort(i, dir);
      });
      return button;
    });
    return (column, dir) => {
      heads.forEach((th, i) => {
        if (i === column) th.setAttribute("aria-sort", dir);
        else th.removeAttribute("aria-sort");
      });
      return buttons;
    };
  }

  function compareRows(rows, column, dir) {
    const sign = dir === "descending" ? -1 : 1;
    return rows.sort((a, b) => sign * collator.compare(cellKey(a, column), cellKey(b, column)));
  }

  // -- all entries -----------------------------------------------------------------------------

  function entries(root) {
    const table = root.querySelector("table");
    const body = table.tBodies[0];
    const all = Array.from(body.rows);
    const text = new Map(all.map((r) => [r, r.textContent.toLowerCase()]));
    const order = new Map(all.map((r, i) => [r, i]));
    const form = root.querySelector(".lg-filters");
    const input = form.querySelector("input[type=search]");
    const pills = Array.from(form.querySelectorAll("button[data-facet]"));
    const selects = Array.from(form.querySelectorAll("select[data-facet]"));
    const line = root.querySelector(".lg-status-line output");
    const pager = root.querySelector(".lg-pages");
    const pagerList = pager.querySelector("ul");
    const state = { q: "", sort: -1, dir: "ascending", page: 1, facets: {} };

    const params = new URLSearchParams(location.search);
    state.q = params.get("q") ?? "";
    for (const name of ["kind", "project", "area", "status"]) {
      const v = params.get(name);
      if (v) state.facets[name] = new Set(v.split(","));
    }
    state.sort = Number(params.get("sort") ?? -1);
    state.dir = params.get("dir") === "desc" ? "descending" : "ascending";
    state.page = Math.max(1, Number(params.get("page") ?? 1) || 1);

    const markSort = sortable(table, (column, dir) => {
      state.sort = column;
      state.dir = dir;
      state.page = 1;
      apply();
    });

    form.hidden = false;
    pager.hidden = false;
    input.value = state.q;
    const sync = () => {
      for (const b of pills) {
        const on = state.facets[b.dataset.facet]?.has(b.dataset.value) ?? false;
        b.setAttribute("aria-pressed", String(on));
      }
      for (const s of selects) s.value = [...(state.facets[s.dataset.facet] ?? [])][0] ?? "";
    };
    input.addEventListener("input", () => {
      state.q = input.value;
      state.page = 1;
      apply();
    });
    for (const b of pills) {
      b.addEventListener("click", () => {
        const set = (state.facets[b.dataset.facet] ??= new Set());
        set.has(b.dataset.value) ? set.delete(b.dataset.value) : set.add(b.dataset.value);
        state.page = 1;
        apply();
      });
    }
    for (const s of selects) {
      s.addEventListener("change", () => {
        state.facets[s.dataset.facet] = new Set(s.value ? [s.value] : []);
        state.page = 1;
        apply();
      });
    }

    const pageButton = (label, page, current, name) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      if (name) b.setAttribute("aria-label", name);
      if (current) b.setAttribute("aria-current", "page");
      if (page === null) b.disabled = true;
      else
        b.addEventListener("click", () => {
          state.page = page;
          apply();
          table.scrollIntoView({ block: "start" });
          window.scrollBy(0, -parseFloat(getComputedStyle(document.body).getPropertyValue("--lg-top") || "0") - 8);
        });
      li.append(b);
      return li;
    };

    function apply() {
      const words = state.q.toLowerCase().split(/\s+/).filter(Boolean);
      const facets = Object.entries(state.facets).filter(([, s]) => s.size);
      const hit = (r) =>
        facets.every(([name, s]) => s.has(r.dataset[name])) &&
        words.every((w) => text.get(r).includes(w));
      let rows = all.filter(hit);
      if (state.sort >= 0) compareRows(rows, state.sort, state.dir);
      else rows.sort((a, b) => order.get(a) - order.get(b));
      const pages = Math.max(1, Math.ceil(rows.length / PAGE));
      state.page = Math.min(state.page, pages);
      const start = (state.page - 1) * PAGE;
      const shown = new Set(rows.slice(start, start + PAGE));
      const fragment = document.createDocumentFragment();
      for (const r of rows) fragment.append(r);
      const matched = new Set(rows);
      for (const r of all) if (!matched.has(r)) fragment.append(r);
      body.append(fragment);
      for (const r of all) r.hidden = !shown.has(r);
      markSort(state.sort, state.dir);
      sync();

      line.textContent = rows.length
        ? `Showing ${start + 1}–${start + shown.size} of ${rows.length} entries` +
          (rows.length < all.length ? ` (${all.length} in all)` : "")
        : `No entry matches (${all.length} in all)`;

      pagerList.replaceChildren();
      pagerList.append(pageButton("‹", state.page > 1 ? state.page - 1 : null, false, "Previous page"));
      const near = new Set([1, pages, state.page - 1, state.page, state.page + 1]);
      let gap = false;
      for (let p = 1; p <= pages; p++) {
        if (!near.has(p)) {
          if (!gap) {
            const li = document.createElement("li");
            li.textContent = "…";
            li.setAttribute("aria-hidden", "true");
            pagerList.append(li);
          }
          gap = true;
          continue;
        }
        gap = false;
        pagerList.append(pageButton(String(p), p, p === state.page, `Page ${p}`));
      }
      pagerList.append(pageButton("›", state.page < pages ? state.page + 1 : null, false, "Next page"));

      const out = new URLSearchParams();
      if (state.q) out.set("q", state.q);
      for (const [name, s] of facets) out.set(name, [...s].join(","));
      if (state.sort >= 0) {
        out.set("sort", String(state.sort));
        if (state.dir === "descending") out.set("dir", "desc");
      }
      if (state.page > 1) out.set("page", String(state.page));
      const query = out.toString();
      history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
    }
    apply();
  }

  // -- a facts page ----------------------------------------------------------------------------

  function facts(root) {
    for (const area of root.querySelectorAll(".lg-area")) {
      const first = Number(area.dataset.first);
      const rows = Array.from(area.querySelectorAll("tbody tr"));
      const more = area.querySelector(".lg-more");
      if (!more || rows.length <= first) continue;
      const button = more.querySelector("button");
      const label = button.textContent;
      const show = (all) => {
        rows.forEach((r, i) => (r.hidden = !all && i >= first));
        button.setAttribute("aria-expanded", String(all));
        button.textContent = all ? `Show the first ${first}` : label;
      };
      button.addEventListener("click", () => show(button.getAttribute("aria-expanded") !== "true"));
      more.hidden = false;
      show(false);
    }

    const split = root.querySelector(".lg-split");
    const panel = root.querySelector(".lg-panel");
    if (!split || !panel) return;
    const wide = matchMedia("(min-width: 1200px)");
    let opener = null;
    const close = () => {
      panel.hidden = true;
      panel.replaceChildren();
      split.classList.remove("lg-has-panel");
      opener?.focus();
    };
    root.addEventListener("click", (event) => {
      const link = event.target.closest("a.lg-id");
      if (!link || !wide.matches || event.metaKey || event.ctrlKey || event.shiftKey) return;
      const id = decodeURIComponent(link.hash.slice(1));
      const section = document.getElementById(id);
      if (!section) return;
      event.preventDefault();
      opener = link;
      const copy = section.cloneNode(true);
      for (const el of [copy, ...copy.querySelectorAll("[id]")]) el.removeAttribute("id");
      for (const el of copy.querySelectorAll(".anchorjs-link")) el.remove();
      const heading = copy.querySelector("h1, h2, h3, h4");
      if (heading) heading.tabIndex = -1;
      const bar = document.createElement("div");
      bar.className = "lg-panel-bar";
      const permalink = document.createElement("a");
      permalink.href = `#${id}`;
      permalink.textContent = "Open in the page";
      const shut = document.createElement("button");
      shut.type = "button";
      shut.textContent = "×";
      shut.setAttribute("aria-label", "Close the fact");
      shut.addEventListener("click", close);
      bar.append(permalink, shut);
      panel.replaceChildren(bar, copy);
      panel.setAttribute("aria-label", `Fact ${id}`);
      panel.hidden = false;
      split.classList.add("lg-has-panel");
      panel.scrollTop = 0;
      (heading ?? panel).focus({ preventScroll: true });
    });
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close();
    });
  }

  // -- coverage ----------------------------------------------------------------------------------

  function coverage(root) {
    const list = root.querySelector(".lg-areatabs");
    const tabs = Array.from(list.querySelectorAll("button[data-area]"));
    const panels = tabs.map((t) => document.getElementById(t.dataset.area));
    list.hidden = false;
    list.setAttribute("role", "tablist");
    list.setAttribute("aria-label", "Areas");
    const select = (i, focus) => {
      tabs.forEach((t, j) => {
        t.setAttribute("aria-selected", String(i === j));
        t.tabIndex = i === j ? 0 : -1;
        panels[j].hidden = i !== j;
      });
      if (focus) tabs[i].focus();
      history.replaceState(null, "", `#${tabs[i].dataset.area}`);
    };
    tabs.forEach((t, i) => {
      t.setAttribute("role", "tab");
      t.id = `tab-${t.dataset.area}`;
      t.setAttribute("aria-controls", t.dataset.area);
      panels[i].setAttribute("role", "tabpanel");
      panels[i].setAttribute("aria-labelledby", t.id);
      t.addEventListener("click", () => select(i, false));
      t.addEventListener("keydown", (event) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (step) select((i + step + tabs.length) % tabs.length, true);
        if (event.key === "Home") select(0, true);
        if (event.key === "End") select(tabs.length - 1, true);
      });
    });
    const start = tabs.findIndex((t) => `#${t.dataset.area}` === location.hash);
    if (start >= 0) select(start, false);
    else {
      tabs.forEach((t, j) => {
        t.setAttribute("aria-selected", String(j === 0));
        t.tabIndex = j === 0 ? 0 : -1;
        panels[j].hidden = j !== 0;
      });
    }
  }

  const ready = (fn) =>
    document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", fn) : fn();
  ready(() => {
    stickyTop();
    document.querySelectorAll("[data-lg-entries]").forEach(entries);
    document.querySelectorAll("[data-lg-facts]").forEach(facts);
    document.querySelectorAll("[data-lg-coverage]").forEach(coverage);
  });
})();
