// UI. Reads only this site's own /data/ files (the data branch); never contacts the booking sites.
import {
  arrange, decodeCatalog, decodeSites, filterRows, naturalCompare, parseOrigin, select, sortRows, toCsv,
} from "./logic.js";
import { geocode } from "./geocode.js";
import { CampMap } from "./map.js";

const DATA = "/data";
const SHOWN_COLUMNS = [
  "campground", "site", "loop", "type", "Capacity/Size Rating", "fit", "Max Vehicle Length", "Driveway Length", "Site Length", "Driveway Entry",
  "Driveway Surface", "Driveway Grade", "Site Height/Overhead Clearance", "Max Num of Vehicles",
  "Electricity Hookup", "Water Hookup", "Sewer Hookup",
];
// Short headers keep the table narrow; the full name is the header's tooltip.
const LABELS = {
  campground: "Campground", site: "Site", loop: "Loop", type: "Type", fit: "Fits (ft)",
  "Capacity/Size Rating": "Single/Double",
  "Max Vehicle Length": "Max vehicle (ft)", "Driveway Length": "Driveway (ft)", "Site Length": "Site len (ft)",
  "Driveway Entry": "Entry", "Driveway Surface": "Surface", "Driveway Grade": "Grade",
  "Site Height/Overhead Clearance": "Clearance (ft)", "Max Num of Vehicles": "Vehicles",
  "Electricity Hookup": "Electric (A)", "Water Hookup": "Water", "Sewer Hookup": "Sewer",
};
const WRAP = new Set(["campground", "loop", "type"]);
const NUMERIC_HINT = ">=30";
const TEXT_HINT = "contains";
const NUMERIC_HELP = "Numbers: >=30, >30, <=40, <40, 30-40, or =35";
const TEXT_HELP = "Text: matches what it contains; !text excludes; =text exact";

const state = {
  meta: null,
  catalog: [],          // all providers, decoded
  shown: [],            // after filters + arrange
  selected: new Set(),  // refs
  minLength: 0,
  siteFiles: new Map(), // "us/CA" -> Promise<json>
  zipFiles: new Map(),
  tables: [],           // one per selected campground: {cg, rows, columns, numeric, sort, filters, showFilters, el}
  map: null,
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, attrs = {}, ...children) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) e.append(c instanceof Node ? c : document.createTextNode(c ?? ""));
  return e;
};

async function getJson(path) {
  const r = await fetch(`${DATA}/${path}`);
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

function cached(map, key, load) {
  if (!map.has(key)) map.set(key, load().catch((e) => { map.delete(key); throw e; }));
  return map.get(key);
}

async function init() {
  try {
    state.meta = await getJson("meta.json");
    const providers = Object.keys(state.meta.providers);
    const catalogs = await Promise.all(providers.map((p) => getJson(`${p}/catalog.json`)));
    state.catalog = providers.flatMap((p, i) => decodeCatalog(p, catalogs[i]));
    $("#asof").textContent = providers.map((p) => {
      const m = state.meta.providers[p];
      return `${m.label}: ${m.campgrounds.toLocaleString()} campgrounds, data from ${new Date(m.generated).toLocaleDateString()}`;
    }).join(" · ");
    for (const p of ["us", "ca"]) {
      const box = document.querySelector(`input[name=providers][value=${p}]`);
      if (box && !providers.includes(p)) { box.checked = false; box.disabled = true; }
    }
    restoreFromUrl();
  } catch (e) {
    $("#asof").textContent = `Could not load data (${e.message}).`;
  }
}

function readCriteria(form) {
  const f = new FormData(form);
  const num = (k) => (f.get(k) === "" || f.get(k) == null ? null : Number(f.get(k)));
  return {
    minLength: num("minLength") || 0,
    minSites: num("minSites") || 0,
    near: String(f.get("near") || "").trim(),
    maxMiles: num("maxMiles"),
    states: String(f.get("states") || "").split(/[\s,]+/).map((s) => s.trim().toUpperCase()).filter(Boolean),
    providers: f.getAll("providers"),
    sort: f.get("sort") || "state",
  };
}

/** -> {point, label} or null. ZIPs and lat,lon resolve locally; only addresses go to the geocoder. */
async function resolveOrigin(near) {
  if (!near) return null;
  const o = parseOrigin(near);
  if (o.kind === "point") return { point: o.point, label: `${o.point[0]}, ${o.point[1]}` };
  if (o.kind === "address") return geocode(o.query);
  const chunk = await cached(state.zipFiles, o.zip.slice(0, 2), () => getJson(`zips/${o.zip.slice(0, 2)}.json`));
  if (!chunk[o.zip]) throw new Error(`ZIP ${o.zip} not found (PO-box ZIPs have no location); try an address or "lat,lon"`);
  return { point: chunk[o.zip], label: `center of ZIP ${o.zip}` };
}

async function onSubmit(ev) {
  ev.preventDefault();
  const form = ev.currentTarget;
  const c = readCriteria(form);
  $("#criteria-error").textContent = "";
  let origin = null;
  try {
    if (c.maxMiles != null && !c.near) throw new Error("“Within” needs a ZIP or lat,lon");
    $("#near-match").textContent = c.near && parseOrigin(c.near).kind === "address" ? "Looking up address…" : "";
    const found = await resolveOrigin(c.near);
    origin = found?.point ?? null;
    state.originLabel = found?.label ?? "";
    $("#near-match").textContent = found ? `Distances from: ${found.label}` : "";
  } catch (e) {
    $("#near-match").textContent = "";
    $("#criteria-error").textContent = e.message;
    return;
  }
  history.replaceState(null, "", `?${new URLSearchParams(new FormData(form)).toString()}`);
  state.minLength = c.minLength;
  const picked = select(state.catalog, c);
  // Distance is the default sort; without a starting point there's no distance, so fall back to state.
  state.sortNote = c.sort === "distance" && !origin ? "Sorted by state, then name: enter a Near location to sort by distance." : "";
  const sort = state.sortNote ? "state" : c.sort;
  state.shown = arrange(picked, { origin, maxMiles: c.maxMiles, sort, minLength: c.minLength });
  state.selected = new Set([...state.selected].filter((r) => state.shown.some((x) => x.ref === r)));
  renderList(c, origin);
}

function fmtMiles(m) { return m == null ? "" : `${Math.round(m)} mi`; }

function renderList(c, origin) {
  const body = $("#list tbody");
  body.replaceChildren();
  const frag = document.createDocumentFragment();
  for (const cg of state.shown) {
    const box = el("input", {
      type: "checkbox", "aria-label": `Select ${cg.name}`, checked: state.selected.has(cg.ref), "data-ref": cg.ref,
      onchange: (e) => { e.target.checked ? state.selected.add(cg.ref) : state.selected.delete(cg.ref); updateSelection(); },
    });
    frag.append(el("tr", {},
      el("td", {}, box),
      el("td", { class: "wrap" }, cg.name),
      el("td", {}, cg.state || "?"),
      el("td", { class: "n" }, fmtMiles(cg.miles)),
      el("td", { class: "n" }, cg.sites ?? "?"),
      el("td", { class: "n" }, c.minLength ? (cg.fit ?? "?") : ""),
      el("td", { class: "n" }, cg.max ? `${cg.max} ft` : ""),
      el("td", {}, cg.provider === "us" ? "recreation.gov" : "ReserveCalifornia"),
    ));
  }
  body.append(frag);
  $("#step-list").hidden = false;
  let mapNote = "";
  if (window.L) {
    state.map ??= new CampMap($("#map"), {
      isSelected: (ref) => state.selected.has(ref),
      onToggle: (ref, on) => {
        on ? state.selected.add(ref) : state.selected.delete(ref);
        const box = document.querySelector(`#list tbody input[data-ref="${CSS.escape(ref)}"]`);
        if (box) box.checked = on;
        updateSelection();
      },
    });
    const m = state.map.show(state.shown, origin, origin ? c.maxMiles : null, state.originLabel);
    if (m.unlocated) mapNote = `${m.unlocated} campground(s) have no coordinates and aren't on the map.`;
  } else {
    mapNote = "Map unavailable (the map library didn't load).";
  }
  const unknown = state.shown.filter((x) => x.sites == null).length;
  $("#list-count").textContent = `${state.shown.length.toLocaleString()} campgrounds`;
  $("#list-note").textContent = [
    origin ? "Distances are straight-line; roads are often much longer in the mountains." : "",
    state.sortNote,
    unknown ? `${unknown} have no site count yet and are kept unfiltered.` : "",
    mapNote,
  ].filter(Boolean).join(" ");
  $("#step-list").hidden = false;
  $("#step-sites").hidden = true;
  updateSelection();
  $("#step-list").scrollIntoView({ behavior: "smooth", block: "start" });
}

function updateSelection() {
  state.map?.refresh();
  const n = state.selected.size;
  // the same button at the top and bottom of the list, so it's in reach after scrolling
  for (const btn of document.querySelectorAll(".view-sites")) {
    btn.disabled = n === 0;
    btn.textContent = n ? `View sites of ${n} selected` : "View sites of selected";
  }
  for (const span of document.querySelectorAll(".selected-count")) {
    span.textContent = `${n} of ${state.shown.length.toLocaleString()} selected`;
  }
  $("#select-all").checked = n > 0 && n === state.shown.length;
}

async function viewSites() {
  const picks = state.shown.filter((c) => state.selected.has(c.ref));
  const box = $("#sites");
  box.replaceChildren(el("p", {}, "Loading sites…"));
  $("#step-sites").hidden = false;
  try {
    const files = new Map();
    for (const c of picks) {
      const key = `${c.provider}/${c.state || "XX"}`;
      if (!files.has(key)) {
        files.set(key, cached(state.siteFiles, key, () => getJson(`${c.provider}/sites/${c.state || "XX"}.json`)
          .catch((e) => (String(e.message).includes("404") ? { columns: [], campgrounds: {} } : Promise.reject(e)))));
      }
    }
    const loaded = new Map(await Promise.all([...files].map(async ([k, p]) => [k, await p])));
    renderSites(picks, loaded);
  } catch (e) {
    box.replaceChildren(el("p", { class: "error" }, `Could not load sites (${e.message}).`));
  }
  $("#step-sites").scrollIntoView({ behavior: "smooth", block: "start" });
}

const FUNNEL = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4h18l-7 8.5V19l-4 2v-8.5z"/></svg>';
const DEFAULT_SORT = ["Driveway Length", "fit"];  // first column the campground has wins; longest first

function renderSites(picks, loaded) {
  // One table per campground; each keeps its own sort and filters.
  state.tables = picks.map((cg) => {
    const json = loaded.get(`${cg.provider}/${cg.state || "XX"}`);
    const rows = decodeSites(json, cg.id)
      .sort((a, b) => naturalCompare(a.loop, b.loop) || naturalCompare(a.site, b.site))
      .map((r) => ({ campground: cg.name, ref: cg.ref, state: cg.state, ...r }));
    const columns = SHOWN_COLUMNS.filter((k) => k !== "campground" && rows.some((r) => r[k] != null && r[k] !== ""));
    const numeric = new Set(columns.filter((k) => rows.some((r) => typeof r[k] === "number")));
    const sortKey = DEFAULT_SORT.find((k) => columns.includes(k)) || null;
    return { cg, rows, columns, numeric, sort: { key: sortKey, dir: "desc" }, filters: {}, showFilters: false, el: null };
  });
  const box = $("#sites");
  box.replaceChildren(...state.tables.map(buildTable));
  for (const t of state.tables) renderTableRows(t);
}

function buildTable(t) {
  const filterBtn = el("button", {
    type: "button", class: "icon-btn filter-toggle", title: "Show filters", "aria-pressed": "false",
    "aria-label": `Filter sites of ${t.cg.name}`,
    onclick: () => {
      t.showFilters = !t.showFilters;
      t.el.querySelector("tr.filters").hidden = !t.showFilters;
      filterBtn.setAttribute("aria-pressed", String(t.showFilters));
      filterBtn.title = t.showFilters ? "Hide filters" : "Show filters";
      if (t.showFilters) t.el.querySelector("tr.filters input")?.focus();
    },
  });
  filterBtn.innerHTML = FUNNEL;
  const clearBtn = el("button", { type: "button", class: "link clear-filters", hidden: true,
    onclick: () => { t.filters = {}; for (const i of t.el.querySelectorAll("tr.filters input")) i.value = ""; renderTableRows(t); } },
  "Clear filters");
  const count = el("span", { class: "muted count" });
  if (t.cg.provider === "ca") count.title = "ReserveCalifornia lists only each site's max vehicle length here; "
    + "the CLI's fetch has driveway grade, surface and hookups.";
  const head = el("h3", {}, t.cg.name, count, filterBtn, clearBtn);
  if (!t.rows.length) {
    t.el = el("article", { class: "site-table" }, head, el("p", { class: "muted" }, "No site details in this data."));
    return t.el;
  }
  const headRow = el("tr", {}, t.columns.map((k) => el("th", { class: t.numeric.has(k) ? "n" : "", title: k },
    el("button", { type: "button", class: "sort", "data-col": k, onclick: () => setSort(t, k) }, LABELS[k] || k))),
  el("th", {}, ""));
  const filterRow = el("tr", { class: "filters", hidden: true }, t.columns.map((k) => el("th", {},
    el("input", {
      type: "search", "aria-label": `Filter ${LABELS[k] || k}`, "data-col": k,
      placeholder: t.numeric.has(k) ? NUMERIC_HINT : TEXT_HINT, title: t.numeric.has(k) ? NUMERIC_HELP : TEXT_HELP,
      oninput: (e) => { t.filters[k] = e.target.value; renderTableRows(t); },
    }))), el("th", {}));
  t.el = el("article", { class: "site-table" }, head,
    el("div", { class: "scroll" }, el("table", {}, el("thead", {}, headRow, filterRow), el("tbody"))));
  return t.el;
}

function setSort(t, key) {
  t.sort = t.sort.key === key
    ? { key, dir: t.sort.dir === "asc" ? "desc" : "asc" }
    : { key, dir: t.numeric.has(key) ? "desc" : "asc" };  // numbers: biggest first is usually wanted
  renderTableRows(t);
}

function visibleRows(t) {
  const onlyFit = $("#only-fit").checked && state.minLength > 0;
  let rows = onlyFit ? t.rows.filter((r) => (r.fit ?? 0) >= state.minLength) : t.rows;
  rows = filterRows(rows, t.filters);
  return t.sort.key ? sortRows(rows, t.sort.key, t.sort.dir) : rows;
}

function renderTableRows(t) {
  if (!t.el) return;
  const onlyFit = $("#only-fit").checked && state.minLength > 0;
  const filtering = Object.values(t.filters).some((v) => String(v ?? "").trim());
  t.el.querySelector(".clear-filters").hidden = !filtering;
  t.el.querySelector(".filter-toggle").classList.toggle("active", filtering);
  const body = t.el.querySelector("tbody");
  if (!body) return;
  const rows = visibleRows(t);
  t.el.querySelector(".count").textContent = ` · ${t.cg.state || "?"} · ${rows.length} of ${t.rows.length} sites`
    + (onlyFit ? ` (fit ${state.minLength} ft)` : "") + (filtering ? " · filtered" : "");
  for (const btn of t.el.querySelectorAll("button.sort")) {
    const active = btn.dataset.col === t.sort.key;
    btn.closest("th").setAttribute("aria-sort", active ? (t.sort.dir === "asc" ? "ascending" : "descending") : "none");
    btn.dataset.dir = active ? t.sort.dir : "";
  }
  const frag = document.createDocumentFragment();
  for (const r of rows) {
    frag.append(el("tr", {},
      t.columns.map((k) => el("td", { class: WRAP.has(k) ? "wrap-sm" : typeof r[k] === "number" ? "n" : "" }, r[k] ?? "")),
      el("td", {}, el("a", { href: r.url, target: "_blank", rel: "noopener" }, "Book ↗"))));
  }
  body.replaceChildren(frag);
  if (!rows.length) body.append(el("tr", {}, el("td", { colspan: t.columns.length + 1, class: "muted" }, "No sites match.")));
}

function renderSiteRows() {
  for (const t of state.tables) renderTableRows(t);
}

function downloadCsv() {
  const cols = ["ref", "campground", "state", ...SHOWN_COLUMNS.filter((k) => k !== "campground"), "campsite_id", "url"];
  const csv = toCsv(cols, state.tables.flatMap(visibleRows).map((r) => cols.map((k) => r[k])));
  const a = el("a", { href: URL.createObjectURL(new Blob([csv], { type: "text/csv" })), download: "campsites.csv" });
  document.body.append(a);
  a.click();
  a.remove();
}

function restoreFromUrl() {
  const params = new URLSearchParams(location.search);
  if (![...params.keys()].length) return;
  const form = $("#criteria");
  for (const box of form.querySelectorAll("input[name=providers]")) box.checked = params.getAll("providers").includes(box.value);
  for (const [k, v] of params) {
    const field = form.elements.namedItem(k);
    if (field && k !== "providers" && "value" in field) field.value = v;
  }
  form.requestSubmit();
}

$("#criteria").addEventListener("submit", onSubmit);
$("#select-all").addEventListener("change", (e) => {
  for (const c of state.shown) e.target.checked ? state.selected.add(c.ref) : state.selected.delete(c.ref);
  for (const box of document.querySelectorAll("#list tbody input")) box.checked = e.target.checked;
  updateSelection();
});
for (const btn of document.querySelectorAll(".view-sites")) btn.addEventListener("click", viewSites);
$("#only-fit").addEventListener("change", () => renderSiteRows());
$("#download-csv").addEventListener("click", downloadCsv);
init();
