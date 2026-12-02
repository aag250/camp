// UI. Reads only this site's own /data/ files (the data branch); never contacts the booking sites.
import {
  arrange, decodeCatalog, decodeSites, decodeUnbookable, directionsUrl, filterRows, LENGTH_BANDS, lengthBand, listFileName,
  makeList, matchesSearch, naturalCompare, parseList, parseOrigin, photoUrl, UNKNOWN_BAND, rvAllowed, rvCatalog, select,
  sortRows, toCsv,
} from "./logic.js";
import { geocode } from "./geocode.js";
import { CampMap, shortSite, SiteMap } from "./map.js";

const DATA = "/data";
// Step 3's column order (the Book link goes right after the site number): lengths, then the site's layout,
// then the rest. Also the CSV's order.
const SHOWN_COLUMNS = [
  "campground", "site", "Driveway Length", "fit", "Max Vehicle Length", "Site Length", "Driveway Grade",
  "Site Height/Overhead Clearance", "Capacity/Size Rating", "Driveway Entry", "Driveway Surface", "type", "loop",
  "Max Num of Vehicles", "Electricity Hookup", "Water Hookup", "Sewer Hookup",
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
  rvOnly: true,         // step 1's "RV sites only": step 2 counts and step 3 rows
  siteFiles: new Map(), // "us/CA" -> Promise<json>
  zipFiles: new Map(),
  matching: [],         // state.shown narrowed by the campground search box
  rowsByRef: new Map(), // ref -> <tr> in the step-2 list
  listView: null,       // {origin, radius} of the current list, for redrawing the map
  tables: [],           // one per selected campground: {cg, rows, columns, numeric, sort, filters, showFilters, el}
  map: null,
  pendingList: null,    // a saved list being loaded: its campgrounds are selected once its search has run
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

// Data files are cached by browsers (vercel.json: an hour, then stale for a day), so each provider's files carry
// its publish time as ?v=, and meta.json itself is always revalidated (cheap: an ETag check).
function dataUrl(path) {
  if (path === "meta.json") return `${DATA}/${path}`;
  const v = state.meta?.providers?.[path.split("/")[0]]?.generated;
  return v ? `${DATA}/${path}?v=${encodeURIComponent(v)}` : `${DATA}/${path}`;
}

async function getJson(path) {
  const r = await fetch(dataUrl(path), path === "meta.json" ? { cache: "no-cache" } : {});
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
    $("#asof").hidden = true;  // the counts and dates are in Settings, on demand
    renderStats(providers.map((p) => state.meta.providers[p]));
    for (const p of ["us", "ca"]) {
      const box = document.querySelector(`input[name=providers][value=${p}]`);
      if (box && !providers.includes(p)) { box.checked = false; box.disabled = true; }
    }
    restoreFromUrl();
  } catch (e) {
    $("#asof").textContent = `Could not load data (${e.message}).`;
  }
}

/**
 * Settings > About the data: what each booking site's data covers. Counts come with meta.json (webexport._stats),
 * so this needs no extra download. Percentages are of the bookable sites (or of the listed campgrounds).
 */
function renderStats(list) {
  const box = $("#data-stats");
  const num = (n) => (n == null ? "–" : n.toLocaleString());
  const cell = (n, of) => {
    if (n == null) return el("td", { class: "n muted" }, "–");
    const pct = of ? n / of * 100 : null;
    // the % slot is always there, so the counts line up
    return el("td", { class: "n" }, num(n), el("small", {}, pct == null ? "" : ` ${pct > 0 && pct < 1 ? "<1" : Math.round(pct)}%`));
  };
  const sites = (m) => m.sites;
  const cgs = (m) => m.campgrounds;
  // [label, value(m, stats), denominator(m), tooltip]
  const groups = [
    ["Campgrounds", [
      ["Listed", (m) => m.campgrounds, null],
      ["With bookable sites listed", (m, s) => s.campgroundsWithSites, cgs],
      ["No site list", (m, s) => s.campgroundsNoSites, cgs, "Campgrounds whose sites the data doesn't list (often first-come or closed)."],
      ["No coordinates (not on the map)", (m, s) => s.campgroundsNoCoords, cgs],
      ["With a site map", (m, s) => s.campgroundsWithSiteMap, cgs, "At least one site has a position, so step 3 can draw its map."],
    ]],
    ["Sites", [
      ["Bookable sites", (m) => m.sites, null],
      ["Not bookable (staff / host; left out)", (m, s) => s.unbookableSites, null],
      ["With a photo", (m, s) => s.photos, sites],
      ["No length listed", (m, s) => s.noLength, sites, "No max vehicle, driveway, site or equipment length: can't be checked against your rig."],
    ]],
    ["Site positions", [
      ["Official GPS position", (m, s) => s.positions?.official, sites],
      ["Estimated (between neighbouring sites)", (m, s) => s.positions?.est, sites, "Halfway between the sites numbered either side; typically about 19 m off."],
      ["Placed by hand", (m, s) => s.positions?.manual, sites, "Placed from the campground's own map image (tools/place_sites.py)."],
      ["On the campground's map picture", (m, s) => s.positions?.mapImage, sites, "ReserveCalifornia: pixel positions on the park's own campground map."],
      ["No position (not on the site map)", (m, s) => s.positions?.none, sites],
    ]],
    ["RV / trailer", [
      ["RV / trailer sites", (m, s) => s.rv?.Yes, sites],
      ["Not for RVs (tent, walk-in, cabin…)", (m, s) => s.rv?.No, sites],
      ["Type doesn't say (kept)", (m, s) => s.rv?.unknown, sites],
    ]],
    ["No value listed", Object.keys(list.find((m) => m.stats)?.stats?.missing || {}).map((a) =>
      [{ type: "Site type", loop: "Loop" }[a] ?? a, (m, s) => s.missing?.[a], sites])],
  ];
  const head = el("tr", {}, el("th", {}, ""), ...list.map((m) => el("th", { class: "n" }, m.label)));
  const body = [];
  for (const [title, rows] of groups) {
    if (!rows.length) continue;
    body.push(el("tr", { class: "group" }, el("th", { colspan: list.length + 1, scope: "colgroup" }, title)));
    for (const [label, value, of, tip] of rows) {
      const vals = list.map((m) => (m.stats || label === "Listed" || label === "Bookable sites" ? value(m, m.stats || {}) : null));
      if (vals.every((v) => !v)) continue;  // nothing to say for any booking site (e.g. no hand placements yet)
      body.push(el("tr", {}, el("th", { scope: "row" }, label, tip ? el("small", { class: "why" }, tip) : ""),
        ...list.map((m, i) => cell(vals[i], of ? of(m) : null))));
    }
  }
  box.replaceChildren(
    el("ul", { class: "sources" }, ...list.map((m) => el("li", {}, el("b", {}, m.label), ": data from ",
      new Date(m.generated).toLocaleDateString(), m.source ? ` (${m.source})` : ""))),
    el("div", { class: "stats-scroll" }, el("table", { class: "stats" }, el("thead", {}, head), el("tbody", {}, body))),
    el("p", { class: "muted fine" }, "Percentages are of the bookable sites (or of the listed campgrounds). \"No value listed\" ",
      "is what the booking site's data leaves blank: for hookups that usually means the site has none. ",
      "ReserveCalifornia's site lists give only each site's type and max vehicle length; the rest needs a request per ",
      "site, which only the command-line tool makes."));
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
    rvOnly: form.elements.rvOnly.checked,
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
  const pending = state.pendingList;  // set by loadList() just before it submits
  state.pendingList = null;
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
  const query = new URLSearchParams(new FormData(form));
  query.delete("rvOnly");
  if (!c.rvOnly) query.set("rv", "0");  // on by default, so old links without it keep RV-only
  history.replaceState(null, "", `?${query.toString()}`);
  state.minLength = c.minLength;
  state.rvOnly = c.rvOnly;
  const picked = select(c.rvOnly ? rvCatalog(state.catalog) : state.catalog, c);
  // Distance is the default sort; without a starting point there's no distance, so fall back to state.
  state.sortNote = c.sort === "distance" && !origin ? "Sorted by state, then name: enter a Near location to sort by distance." : "";
  const sort = state.sortNote ? "state" : c.sort;
  state.shown = arrange(picked, { origin, maxMiles: c.maxMiles, sort, minLength: c.minLength });
  const shownRefs = new Set(state.shown.map((x) => x.ref));
  if (pending) {
    state.selected = new Set(pending.refs.filter((r) => shownRefs.has(r)));
    const missing = pending.refs.length - state.selected.size;
    $("#load-msg").textContent = `Loaded “${pending.name}”: ${state.selected.size} campground(s) selected.`
      + (missing ? ` ${missing} no longer match its search (or are gone from the data) and were left out.` : "");
    $("#list-name").value = pending.name;
  } else {
    state.selected = new Set([...state.selected].filter((r) => shownRefs.has(r)));
  }
  renderList(c, origin);
}

function fmtMiles(m) { return m == null ? "" : `${Math.round(m)} mi`; }

function renderList(c, origin) {
  const body = $("#list tbody");
  body.replaceChildren();
  state.rowsByRef = new Map();
  state.listView = { origin, radius: origin ? c.maxMiles : null };
  // Directions column only when there's a starting point
  $("#list").classList.toggle("has-directions", Boolean(origin));
  const frag = document.createDocumentFragment();
  for (const cg of state.shown) {
    const box = el("input", {
      type: "checkbox", "aria-label": `Select ${cg.name}`, checked: state.selected.has(cg.ref), "data-ref": cg.ref,
      onchange: (e) => setSelected(cg.ref, e.target.checked),
    });
    const tr = el("tr", {},
      el("td", { class: "frozen pick" }, box),  // checkbox and name stay put when the list scrolls sideways
      el("td", { class: "wrap frozen name-col" }, cg.name),
      el("td", {}, cg.state || "?"),
      el("td", { class: "n" }, fmtMiles(cg.miles)),
      el("td", { class: "n" }, cg.sites ?? "?"),
      el("td", { class: "n" }, c.minLength ? (cg.fit ?? "?") : ""),
      el("td", { class: "n" }, cg.max ? `${cg.max} ft` : ""),
      el("td", {}, cg.provider === "us" ? "recreation.gov" : "ReserveCalifornia"),
      el("td", { class: "dir-col" }, directionsLink(c.near, cg)),
    );
    state.rowsByRef.set(cg.ref, tr);
    frag.append(tr);
  }
  body.append(frag);
  $("#step-list").hidden = false;
  let mapNote = "";
  if (window.L) {
    state.map ??= new CampMap($("#map"), {
      isSelected: (ref) => state.selected.has(ref),
      onToggle: (ref, on) => setSelected(ref, on),
    });
    const unlocated = state.shown.filter((x) => x.lat == null).length;
    if (unlocated) mapNote = `${unlocated} campground(s) have no coordinates and aren't on the map.`;
  } else {
    mapNote = "Map unavailable (the map library didn't load).";
  }
  const unknown = state.shown.filter((x) => x.sites == null).length;
  $("#list-note").textContent = [
    origin ? "Distances are straight-line; roads are often much longer in the mountains." : "",
    state.sortNote,
    unknown ? `${unknown} have no site count yet and are kept unfiltered.` : "",
    mapNote,
  ].filter(Boolean).join(" ");
  $("#step-list").hidden = false;
  $("#step-sites").hidden = true;
  applySearch({ fit: true });
  $("#step-list").scrollIntoView({ behavior: "smooth", block: "start" });
}

/** Show only campgrounds whose name matches the search box (rows and map pins); selection is kept. */
function applySearch({ fit = false } = {}) {
  const query = $("#cg-search").value;
  state.matching = state.shown.filter((c) => matchesSearch(c.name, query));
  const visible = new Set(state.matching.map((c) => c.ref));
  for (const [ref, tr] of state.rowsByRef) tr.hidden = !visible.has(ref);
  const { origin, radius } = state.listView || {};
  state.map?.show(state.matching, origin, radius, state.originLabel, { fit });
  const total = state.shown.length.toLocaleString();
  $("#list-count").textContent = query.trim()
    ? `${state.matching.length.toLocaleString()} of ${total} campgrounds match`
    : `${total} campgrounds`;
  updateSelection();
}

let searchTimer = null;
function onSearchInput() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => applySearch(), 150);  // rebuilding thousands of map pins per keystroke would lag
}

/** Link to Google Maps driving directions from the Near text to the campground (no request from this page). */
function directionsLink(near, cg) {
  const url = near && directionsUrl(near, [cg.lat, cg.lon]);
  return url
    ? el("a", { href: url, target: "_blank", rel: "noopener noreferrer", title: `Driving directions from ${near}` }, "Directions ↗")
    : "";
}

/** Select or unselect one campground everywhere it shows (list checkbox, map pin, "Selected" list). */
function setSelected(ref, on) {
  on ? state.selected.add(ref) : state.selected.delete(ref);
  const box = state.rowsByRef?.get(ref)?.querySelector("input");
  if (box) box.checked = on;
  updateSelection();
}

/** The "Selected" list under step 2's list: what's picked so far, in list order, each with a remove button. */
function renderPicked() {
  const picks = state.shown.filter((c) => state.selected.has(c.ref));
  $("#picked").hidden = picks.length === 0;
  $("#picked-list").replaceChildren(...picks.map((cg) => el("li", {},
    el("button", { type: "button", class: "remove", "aria-label": `Unselect ${cg.name}`, title: "Unselect",
      onclick: () => setSelected(cg.ref, false) }, "×"),
    el("span", { class: "name" }, cg.name),
    el("span", { class: "muted" }, [cg.state || "?", fmtMiles(cg.miles),
      state.minLength && cg.fit != null ? `${cg.fit} fit` : ""].filter(Boolean).join(" · ")))));
}

function updateSelection() {
  state.map?.refresh();
  renderPicked();
  const n = state.selected.size;
  // the same button at the top and bottom of the list, so it's in reach after scrolling
  for (const btn of document.querySelectorAll(".unselect-all")) btn.disabled = n === 0;
  for (const btn of document.querySelectorAll(".view-sites")) {
    btn.disabled = n === 0;
    btn.textContent = n ? `View sites of ${n} selected` : "View sites of selected";
  }
  const matchingRefs = new Set(state.matching.map((c) => c.ref));
  const hiddenSelected = [...state.selected].filter((r) => !matchingRefs.has(r)).length;
  for (const span of document.querySelectorAll(".selected-count")) {
    span.textContent = `${n} of ${state.shown.length.toLocaleString()} selected`
      + (hiddenSelected ? ` (${hiddenSelected} hidden by the search)` : "");
  }
  const allPicked = state.matching.every((c) => state.selected.has(c.ref));  // true when nothing matches too
  for (const btn of document.querySelectorAll(".select-all")) btn.disabled = allPicked;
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
// Default order: driveway length, then fit, then max vehicle length (longest first), then site number. The first
// of these the campground has is the sorted column; the rest break ties, also when another column is picked.
const DEFAULT_SORT = [["Driveway Length", "desc"], ["fit", "desc"], ["Max Vehicle Length", "desc"], ["site", "asc"]];

function renderSites(picks, loaded) {
  // One table per campground; each keeps its own sort and filters.
  state.tables = picks.map((cg) => {
    const json = loaded.get(`${cg.provider}/${cg.state || "XX"}`);
    const rows = decodeSites(json, cg.id)
      .sort((a, b) => naturalCompare(a.loop, b.loop) || naturalCompare(a.site, b.site))
      .map((r) => ({ campground: cg.name, ref: cg.ref, state: cg.state, ...r, rv: rvAllowed(r) || null,
        photo: photoUrl(state.meta.providers[cg.provider]?.photoBase, r.photo) }));
    // ReserveCalifornia: no coordinates, but its own campground map picture with each site's pixel position on it
    const mapImage = photoUrl(state.meta.providers[cg.provider]?.photoBase, json.maps?.[cg.id]);
    const columns = SHOWN_COLUMNS.filter((k) => k !== "campground" && rows.some((r) => r[k] != null && r[k] !== ""));
    const numeric = new Set(columns.filter((k) => rows.some((r) => typeof r[k] === "number")));
    const order = DEFAULT_SORT.filter(([k]) => columns.includes(k));
    const unbookable = decodeUnbookable(json, cg.id);
    const located = rows.some((r) => r.lat != null && r.lon != null)
      || Boolean(mapImage && rows.some((r) => r.mapX != null && r.mapY != null));
    // the length the map badges and row bars are coloured by: ReserveCalifornia has no driveway length
    const len = cg.provider === "ca" ? { key: "Max Vehicle Length", label: "Max vehicle" } : { key: "Driveway Length", label: "Driveway" };
    return { cg, rows, unbookable, columns, numeric, sort: { key: order[0]?.[0] ?? null, dir: order[0]?.[1] ?? "asc" }, order, filters: {}, showFilters: false,
      el: null, located, mapImage, len, siteMap: null };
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
  "Clear");
  const count = el("span", { class: "muted count" });
  if (t.cg.provider === "ca") count.title = "ReserveCalifornia lists only each site's max vehicle length here; "
    + "the CLI's fetch has driveway grade, surface and hookups.";
  // Collapsed by default: the heading (name + site count) is a toggle; the table shows every row when open.
  const bodyId = `sites-${t.cg.ref.replace(/\W/g, "-")}`;
  const toggle = el("button", { type: "button", class: "collapse-toggle", "aria-expanded": "false", "aria-controls": bodyId,
    onclick: () => setOpen(t, toggle.getAttribute("aria-expanded") !== "true") }, el("span", { class: "name" }, t.cg.name), count);
  const head = el("h3", {}, toggle);
  if (!t.rows.length) {
    t.el = el("article", { class: "site-table" }, head,
      el("div", { class: "table-body", id: bodyId, hidden: true }, el("p", { class: "muted" }, "No site details in this data.")));
    return t.el;
  }
  // A narrow first column carries each row's driveway-length colour, matching its badge on the site map.
  t.bar = Boolean(t.located) || t.columns.includes(t.len.key);
  // The site number stays put when the table scrolls sideways (CSS .frozen); the Book link comes right after it.
  const cellClass = (k, base) => [base, k === "site" ? "frozen" : ""].filter(Boolean).join(" ");
  const withBook = (cells, book) => [cells[0], book, ...cells.slice(1)];
  const headRow = el("tr", {}, withBook(t.columns.map((k) => el("th", { class: cellClass(k, t.numeric.has(k) ? "n" : ""), title: k },
    el("button", { type: "button", class: "sort", "data-col": k, onclick: () => setSort(t, k) }, LABELS[k] || k))),
  el("th", {}, "")), el("th", { class: "tools" }, filterBtn));  // bug-11: the funnel sits over the columns it filters
  const filterRow = el("tr", { class: "filters", hidden: true }, withBook(t.columns.map((k) => el("th", { class: cellClass(k, "") },
    el("input", {
      type: "search", "aria-label": `Filter ${LABELS[k] || k}`, "data-col": k,
      placeholder: t.numeric.has(k) ? NUMERIC_HINT : TEXT_HINT, title: t.numeric.has(k) ? NUMERIC_HELP : TEXT_HELP,
      oninput: (e) => { t.filters[k] = e.target.value; renderTableRows(t); },
    }))), el("th", {})), el("th", { class: "tools" }, clearBtn));
  // feat-9: map and table side by side on wide screens (CSS: html.side); one above the other otherwise
  const mapBox = t.located && window.L
    ? [el("div", { class: "site-map-col" },
      el("div", { class: "site-map", role: "region", "aria-label": `Map of the sites at ${t.cg.name}` }),
      el("p", { class: "muted site-map-note" }))]
    : [];
  const tbody = el("tbody", { onclick: (e) => onRowClick(t, e) });
  t.el = el("article", { class: "site-table" }, head,
    el("div", { class: `table-body${mapBox.length ? " with-map" : ""}`, id: bodyId, hidden: true },
      ...mapBox,
      el("div", { class: "scroll-x" }, el("table", {}, el("thead", {}, headRow, filterRow), tbody))));
  return t.el;
}

function setOpen(t, open) {
  t.el.querySelector(".collapse-toggle").setAttribute("aria-expanded", String(open));
  t.el.querySelector(".table-body").hidden = !open;
  t.el.classList.toggle("open", open);  // filter buttons only while open (CSS)
  // The site map is made the first time its campground opens: Leaflet needs a visible container to measure.
  const box = t.el.querySelector(".site-map");
  if (open && box) {
    if (!t.siteMap) {
      t.siteMap = new SiteMap(box, { onPick: (r) => { pickSite(t, r.campsite_id); highlightRow(t, r); }, image: t.mapImage });
      renderSiteMap(t, visibleRows(t));
    } else {
      t.siteMap.resize();
    }
  }
}

const MAP_BANDS = { band: lengthBand, bands: LENGTH_BANDS, unknown: UNKNOWN_BAND };

function renderSiteMap(t, rows) {
  if (!t.siteMap) return;
  const listed = new Set(rows);
  const valid = new Set(visibleRows(t, { ignoreFit: true }));  // passes everything but the rig length
  const kind = (r) => (listed.has(r) ? "on" : valid.has(r) ? "short" : "off");
  const items = [...t.rows.map((r) => ({ r, kind: kind(r) })), ...t.unbookable.map((r) => ({ r, kind: "unbookable" }))];
  t.siteMap.show(items, t.len.key, { ...MAP_BANDS, label: `${t.len.label} (ft)`, rig: state.minLength });
  t.siteMap.highlight(t.picked, { pan: false });
  // The legend explains the colours; the note only names listed sites the map can't show.
  const unplaced = rows.filter((r) => !t.siteMap.placed(r)).sort((a, b) => naturalCompare(a.site, b.site));
  const note = t.el.querySelector(".site-map-note");
  const lines = [];
  // Only when the map shows estimated positions (sitepos.py "est"): a short line, the details in its tooltip.
  const est = t.rows.filter((r) => r.pos === "est" && r.lat != null).map((r) => shortSite(r.site)).sort(naturalCompare);
  if (est.length) {
    const one = est.length === 1;
    const tip = `${one ? "Site" : "Sites"} ${est.join(", ")} (marked ~ with a dotted border) ${one ? "has" : "have"} no position `
      + `in recreation.gov's data, so ${one ? "it is" : "each is"} placed halfway between its neighbouring site numbers (14 between 13 `
      + "and 15). That's typically about 19 m off, roughly one site-width: right area, maybe not the exact spot.";
    lines.push(el("span", { class: "note-line" }, "Contains some estimated locations ",
      el("span", { class: "tip", tabindex: "0", role: "note", "aria-label": tip, "data-tip": tip }, "ⓘ")));
  }
  // drawn like the map's badges (same colours); a click finds the row, as on the map
  if (unplaced.length) {
    const why = t.mapImage ? "not marked on ReserveCalifornia's map" : "no position in recreation.gov's data";
    lines.push(el("span", { class: "note-line" }, `Not on the map (${why}): `,
      ...unplaced.map((r) => el("button", { type: "button", class: `site-badge ${lengthBand(r[t.len.key]).cls}`,
        title: `Site ${r.site}: ${t.len.label.toLowerCase()} ${lengthBand(r[t.len.key]).label}. Click to find its row.`,
        "data-id": r.campsite_id,
        "aria-pressed": String(String(r.campsite_id) === t.picked),
        onclick: () => { pickSite(t, r.campsite_id); highlightRow(t, r); } }, shortSite(r.site)))));
  }
  note.replaceChildren(...lines);
  note.hidden = !lines.length;
}

/**
 * bug-12: a click on a site's row (not on its links / buttons) selects it: the row stays highlighted and its dot on
 * the map is ringed and brought into view (or its badge under the map, when it has no position). Again: unselect.
 */
function onRowClick(t, e) {
  if (e.target.closest("a, button, input")) return;
  const tr = e.target.closest("tr[data-id]");
  if (!tr) return;
  pickSite(t, t.picked === tr.dataset.id ? null : tr.dataset.id, { pan: true });
}

function pickSite(t, id, { pan = false } = {}) {
  t.picked = id == null ? null : String(id);
  for (const tr of t.el.querySelectorAll("tbody tr[data-id]")) {
    const on = tr.dataset.id === t.picked;
    tr.classList.toggle("picked", on);
    if (on) tr.setAttribute("aria-selected", "true"); else tr.removeAttribute("aria-selected");
  }
  for (const b of t.el.querySelectorAll(".site-map-note .site-badge")) b.setAttribute("aria-pressed", String(b.dataset.id === t.picked));
  t.siteMap?.highlight(t.picked, { pan });
}

function highlightRow(t, r) {
  const tr = t.el.querySelector(`tbody tr[data-id="${CSS.escape(String(r.campsite_id))}"]`);
  if (!tr) return;
  tr.scrollIntoView({ behavior: "smooth", block: "center" });
  tr.classList.remove("flash");
  void tr.offsetWidth;  // restart the animation
  tr.classList.add("flash");
}

function setSort(t, key) {
  t.sort = t.sort.key === key
    ? { key, dir: t.sort.dir === "asc" ? "desc" : "asc" }
    : { key, dir: t.numeric.has(key) ? "desc" : "asc" };  // numbers: biggest first is usually wanted
  renderTableRows(t);
}

/** The rows the table lists; ignoreFit: as if "Only sites that fit" were off (the map's "too short" sites). */
function visibleRows(t, { ignoreFit = false } = {}) {
  const onlyFit = !ignoreFit && $("#only-fit").checked && state.minLength > 0;
  let rows = onlyFit ? t.rows.filter((r) => (r.fit ?? 0) >= state.minLength) : t.rows;
  if (state.rvOnly) rows = rows.filter((r) => r.rv !== "No");  // unknown stays visible
  rows = filterRows(rows, t.filters);
  return t.sort.key ? sortRows(rows, t.sort.key, t.sort.dir, t.order) : rows;
}

function renderTableRows(t) {
  if (!t.el) return;
  const onlyFit = $("#only-fit").checked && state.minLength > 0;
  const filtering = Object.values(t.filters).some((v) => String(v ?? "").trim());
  const body = t.el.querySelector("tbody");
  if (!body) return;  // "No site details": no table, no filter buttons
  t.el.querySelector(".clear-filters").hidden = !filtering;
  t.el.querySelector(".filter-toggle").classList.toggle("active", filtering);
  const rows = visibleRows(t);
  t.el.querySelector(".count").textContent = ` · ${t.cg.state || "?"} · ${rows.length} of ${t.rows.length} sites`
    + (onlyFit ? ` (fit ${state.minLength} ft)` : "") + (state.rvOnly ? " · RV sites" : "")
    + (filtering ? " · filtered" : "");
  // Collapsed headings are cut to one line (CSS); the tooltip keeps the full text.
  t.el.querySelector(".collapse-toggle").title = t.cg.name + t.el.querySelector(".count").textContent;
  for (const btn of t.el.querySelectorAll("button.sort")) {
    const active = btn.dataset.col === t.sort.key;
    btn.closest("th").setAttribute("aria-sort", active ? (t.sort.dir === "asc" ? "ascending" : "descending") : "none");
    btn.dataset.dir = active ? t.sort.dir : "";
  }
  const frag = document.createDocumentFragment();
  for (const r of rows) {
    const band = lengthBand(r[t.len.key]);
    // the driveway colour bar sits inside the (frozen) site cell, at its left edge
    const cells = t.columns.map((k) => (k === "site"
      ? el("td", { class: "frozen site-cell" },
        t.bar ? el("span", { class: `bar ${band.cls}`, title: `${t.len.label}: ${band.label}` }) : "",
        r.photo ? photoButton(r) : (r.site ?? ""))
      : el("td", { class: WRAP.has(k) ? "wrap-sm" : typeof r[k] === "number" ? "n" : "" }, r[k] ?? "")));
    const picked = t.picked != null && String(r.campsite_id) === t.picked;
    frag.append(el("tr", { "data-id": r.campsite_id, class: picked ? "picked" : false, "aria-selected": picked ? "true" : false },
      cells[0], el("td", { class: "book" }, el("a", { href: r.url, target: "_blank", rel: "noopener",
        title: `Book site ${r.site} on ${t.cg.provider === "ca" ? "ReserveCalifornia" : "recreation.gov"} (opens a new tab)`,
        "aria-label": `Book site ${r.site}` }, "↗")), cells.slice(1), el("td", { class: "tools" })));
  }
  body.replaceChildren(frag);
  renderSiteMap(t, rows);
  if (!rows.length) body.append(el("tr", {}, el("td", { colspan: t.columns.length + 2, class: "muted" }, "No sites match.")));
}

// feat-4: site photos. Links come from the data; the visitor's browser loads the image from the booking site's
// CDN, only after the pointer rests on a site number (or it gets focus / a tap), one photo at a time.
const PHOTO_DELAY_MS = 350;
let photoTimer = null;
let photoFor = null;

function photoButton(r) {
  const btn = el("button", { type: "button", class: "site-photo", "aria-label": `Site ${r.site}: show photo` },
    String(r.site), el("span", { class: "cam", "aria-hidden": "true" }, " 📷"));
  const show = () => showPhoto(btn, r);
  btn.addEventListener("mouseenter", () => { clearTimeout(photoTimer); photoTimer = setTimeout(show, PHOTO_DELAY_MS); });
  btn.addEventListener("mouseleave", hidePhoto);
  btn.addEventListener("focus", show);
  btn.addEventListener("blur", hidePhoto);
  btn.addEventListener("click", () => (photoFor === btn ? hidePhoto() : show()));  // touch
  return btn;
}

function showPhoto(anchor, r) {
  clearTimeout(photoTimer);
  const pop = $("#photo-pop");
  const img = pop.querySelector("img");
  photoFor = anchor;
  pop.querySelector(".cap").textContent = `${r.campground} · site ${r.site}`;
  pop.classList.remove("failed");
  if (img.getAttribute("src") !== r.photo) {
    pop.classList.add("loading");
    img.onload = () => pop.classList.remove("loading");
    img.onerror = () => { pop.classList.remove("loading"); pop.classList.add("failed"); };
    img.alt = `Photo of ${r.campground} site ${r.site}`;
    img.src = r.photo;
  }
  pop.hidden = false;
  const a = anchor.getBoundingClientRect();
  const w = pop.offsetWidth;
  const left = Math.min(window.scrollX + a.right + 8, window.scrollX + document.documentElement.clientWidth - w - 8);
  pop.style.left = `${Math.max(8, left)}px`;
  pop.style.top = `${window.scrollY + a.top - 8}px`;
}

function hidePhoto() {
  clearTimeout(photoTimer);
  photoFor = null;
  $("#photo-pop").hidden = true;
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
  applyCriteria(params);
  $("#criteria").requestSubmit();
}

/** Fill step 1 from a query string's parameters (a shared link, or a saved list's search). */
function applyCriteria(params) {
  const form = $("#criteria");
  for (const box of form.querySelectorAll("input[name=providers]")) box.checked = params.getAll("providers").includes(box.value);
  form.elements.rvOnly.checked = params.get("rv") !== "0";
  for (const [k, v] of params) {
    const field = form.elements.namedItem(k);
    if (field && k !== "providers" && "value" in field) field.value = v;
  }
  sortChosen = params.has("sort") && params.get("sort") !== "distance";
  syncDistanceOption();
}

// Saved campground lists: in this browser (localStorage, "Saved lists" in step 1) or as a .json file the visitor
// keeps. A list keeps its search (step 1) and its campgrounds; loading re-runs the search and selects them.
const LISTS_KEY = "campinfo.lists";
function readLists() {
  try {
    const all = JSON.parse(localStorage.getItem(LISTS_KEY) || "{}");
    return all && typeof all === "object" ? all : {};
  } catch { return {}; }
}
function renderSavedLists(selectName) {
  const lists = Object.entries(readLists()).sort(([, a], [, b]) => String(b.saved).localeCompare(String(a.saved)));
  const select = $("#saved-lists");
  select.replaceChildren(...lists.map(([name, doc]) => el("option", { value: name },
    `${name} (${doc.campgrounds?.length ?? 0})`)));
  if (selectName) select.value = selectName;
  document.querySelector(".browser-lists").hidden = lists.length === 0;
}
function currentList() {
  const picks = state.shown.filter((c) => state.selected.has(c.ref));
  const name = $("#list-name").value.trim() || `Campgrounds ${new Date().toLocaleDateString()}`;
  return makeList(name, location.search.slice(1), picks);
}
function loadList(list) {
  if (!state.catalog.length) { $("#load-msg").textContent = "The campground data is still loading; try again in a moment."; return; }
  if (list.criteria) applyCriteria(new URLSearchParams(list.criteria));
  state.pendingList = list;
  $("#load-msg").textContent = `Loading “${list.name}”…`;
  $("#criteria").requestSubmit();
}
$("#save-list").addEventListener("click", () => {
  const doc = currentList();
  const lists = readLists();
  if (lists[doc.name] && !window.confirm(`Replace the saved list “${doc.name}”?`)) return;
  lists[doc.name] = doc;
  try {
    localStorage.setItem(LISTS_KEY, JSON.stringify(lists));
  } catch {
    $("#save-msg").textContent = "This browser won't save it (storage is off or full). Use Download file instead.";
    return;
  }
  renderSavedLists(doc.name);
  $("#save-msg").textContent = `Saved “${doc.name}” (${doc.campgrounds.length} campgrounds) in this browser. `
    + "Load it from Saved lists in step 1.";
});
$("#download-list").addEventListener("click", () => {
  const doc = currentList();
  const url = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1)], { type: "application/json" }));
  const a = el("a", { href: url, download: listFileName(doc.name) });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  $("#save-msg").textContent = `Downloaded “${doc.name}” (${doc.campgrounds.length} campgrounds). Open it later with `
    + "Open list file… in step 1.";
});
$("#load-list").addEventListener("click", () => {
  const name = $("#saved-lists").value;
  try {
    loadList(parseList(readLists()[name]));
  } catch (e) {
    $("#load-msg").textContent = `Couldn't load “${name}”: ${e.message}.`;
  }
});
$("#delete-list").addEventListener("click", () => {
  const name = $("#saved-lists").value;
  if (!name || !window.confirm(`Delete the saved list “${name}” from this browser?`)) return;
  const lists = readLists();
  delete lists[name];
  try { localStorage.setItem(LISTS_KEY, JSON.stringify(lists)); } catch { /* storage off: nothing to delete */ }
  renderSavedLists();
  $("#load-msg").textContent = `Deleted “${name}”.`;
});
$("#open-list-file").addEventListener("click", () => $("#list-file").click());
$("#list-file").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  e.target.value = "";  // the same file can be opened again
  if (!file) return;
  try {
    if (file.size > 1_000_000) throw new Error("the file is too big for a campground list");
    loadList(parseList(await file.text()));
  } catch (err) {
    $("#load-msg").textContent = `Couldn't open ${file.name}: ${err.message}.`;
  }
});
renderSavedLists();

$("#criteria").addEventListener("submit", onSubmit);

// bug-8: "Distance" only makes sense with a starting point. Grey it out while Near is empty; when Near gets a
// value, go back to sorting by distance unless the visitor picked another sort themselves.
let sortChosen = false;
function syncDistanceOption() {
  const form = $("#criteria");
  const option = form.elements.sort.querySelector('option[value="distance"]');
  const hasNear = form.elements.near.value.trim() !== "";
  option.disabled = !hasNear;
  option.textContent = hasNear ? "Distance" : "Distance (enter Near first)";
  if (!hasNear && form.elements.sort.value === "distance") form.elements.sort.value = "state";
  else if (hasNear && !sortChosen) form.elements.sort.value = "distance";
}
$("#criteria").elements.near.addEventListener("input", syncDistanceOption);
// bug-9: the (i) tooltips sit inside <label>s; keep a tap on them from jumping focus to the input
for (const tip of document.querySelectorAll(".tip")) {
  tip.addEventListener("click", (e) => { e.preventDefault(); tip.focus(); });
}
$("#criteria").elements.sort.addEventListener("change", () => { sortChosen = true; });
syncDistanceOption();
// Select all: only the campgrounds the search is showing (Unselect all clears everything)
for (const btn of document.querySelectorAll(".select-all")) {
  btn.addEventListener("click", () => {
    for (const c of state.matching) {
      state.selected.add(c.ref);
      const box = state.rowsByRef.get(c.ref)?.querySelector("input");
      if (box) box.checked = true;
    }
    updateSelection();
  });
}
$("#cg-search").addEventListener("input", onSearchInput);
// Step 2's list scrolls inside a box; the grip under it resizes the box (pointer drag or arrow keys), remembered
// per browser. CSSOM style changes are allowed by the CSP (it blocks only inline style attributes in markup).
const LIST_H_KEY = "campinfo.listHeight";
const listBox = $("#list-box");
const grip = $("#list-grip");
function setListHeight(px, save = true) {
  const h = Math.round(Math.max(120, Math.min(px, window.innerHeight * 0.95)));
  listBox.style.height = `${h}px`;
  grip.setAttribute("aria-valuenow", String(h));
  if (save) try { localStorage.setItem(LIST_H_KEY, String(h)); } catch { /* storage disabled */ }
}
grip.addEventListener("pointerdown", (e) => {
  e.preventDefault();
  grip.setPointerCapture(e.pointerId);
  grip.classList.add("dragging");
  const startY = e.clientY;
  const startH = listBox.getBoundingClientRect().height;
  const move = (m) => setListHeight(startH + m.clientY - startY, false);
  const end = () => {
    grip.classList.remove("dragging");
    grip.removeEventListener("pointermove", move);
    setListHeight(listBox.getBoundingClientRect().height);
  };
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", end, { once: true });
  grip.addEventListener("pointercancel", end, { once: true });
});
grip.addEventListener("keydown", (e) => {
  const step = { ArrowUp: -40, ArrowDown: 40, PageUp: -200, PageDown: 200 }[e.key];
  if (!step) return;
  e.preventDefault();
  setListHeight(listBox.getBoundingClientRect().height + step);
});
try {
  const saved = Number(localStorage.getItem(LIST_H_KEY));
  if (saved > 0) setListHeight(saved, false);
} catch { /* storage disabled: the CSS default (half the screen) */ }

// bug-10: clear every selection, including campgrounds the search is hiding
for (const btn of document.querySelectorAll(".unselect-all")) {
  btn.addEventListener("click", () => {
    state.selected.clear();
    for (const tr of state.rowsByRef.values()) tr.querySelector("input").checked = false;
    updateSelection();
  });
}
for (const btn of document.querySelectorAll(".view-sites")) btn.addEventListener("click", viewSites);
$("#only-fit").addEventListener("change", () => renderSiteRows());
$("#download-csv").addEventListener("click", downloadCsv);
$("#expand-all").addEventListener("click", () => { for (const t of state.tables) setOpen(t, true); });
$("#collapse-all").addEventListener("click", () => { for (const t of state.tables) setOpen(t, false); });

// feat-9: map and list side by side (html.side) or stacked. "auto": side by side on wide, landscape screens
// (desktops), stacked on phones. The choice is remembered in this browser; the maps follow their boxes' size.
const LAYOUT_KEY = "campinfo.layout";
const WIDE = window.matchMedia("(min-width: 1000px) and (orientation: landscape)");
function applyLayout() {
  const choice = document.querySelector('input[name="layout"]:checked')?.value || "auto";
  document.documentElement.classList.toggle("side", choice === "side" || (choice === "auto" && WIDE.matches));
}
try {
  const saved = localStorage.getItem(LAYOUT_KEY);
  const input = saved && document.querySelector(`input[name="layout"][value="${CSS.escape(saved)}"]`);
  if (input) input.checked = true;
} catch { /* storage disabled: automatic */ }
for (const input of document.querySelectorAll('input[name="layout"]')) {
  input.addEventListener("change", () => {
    try { localStorage.setItem(LAYOUT_KEY, input.value); } catch { /* storage disabled */ }
    applyLayout();
  });
}
WIDE.addEventListener("change", applyLayout);
applyLayout();
// the settings panel closes on a click elsewhere or Escape
const settings = $("#settings");
document.addEventListener("click", (e) => { if (settings.open && !settings.contains(e.target)) settings.open = false; });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && settings.open) { settings.open = false; settings.querySelector("summary").focus(); }
});

// bug-13: a tooltip is centred under its (i); near a screen edge, shift it back inside (the --tip-shift variable;
// CSSOM, which the CSP allows). Its width is taken as the CSS maximum, which is enough to keep it on screen.
function fitTip(tip) {
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  const vw = document.documentElement.clientWidth;
  const width = Math.min(18 * rem, vw - rem);
  const r = tip.getBoundingClientRect();
  const centre = r.left + r.width / 2;
  const margin = rem / 2;
  let shift = 0;
  if (centre - width / 2 < margin) shift = margin - (centre - width / 2);
  else if (centre + width / 2 > vw - margin) shift = vw - margin - (centre + width / 2);
  tip.style.setProperty("--tip-shift", `${Math.round(shift)}px`);
}
for (const type of ["mouseover", "focusin", "touchstart"]) {
  document.addEventListener(type, (e) => {
    const tip = e.target instanceof Element && e.target.closest(".tip");
    if (tip) fitTip(tip);
  }, { passive: true });
}
init();
