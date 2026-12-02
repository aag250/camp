// Developer tool (tools/place_sites.py): place recreation.gov sites that have no position by hand.
"use strict";

const $ = (s) => document.querySelector(s);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
const shortSite = (n) => String(n).replace(/^\s*site\s*:?\s*/i, "");
const naturalCompare = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });

let all = [];
let cg = null;        // the open campground's detail
let selected = null;  // campsite id waiting to be placed
let map;
let layer;
let fitted = false;

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || res.status);
  return json;
}

function initMap(imagery) {
  map = L.map("map", { zoomSnap: 0.25 }).setView([39, -98], 4);
  const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 20, maxNativeZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
  if (imagery) {
    const air = L.tileLayer(imagery.url, { maxZoom: 20, maxNativeZoom: 19, attribution: imagery.attribution });
    L.control.layers({ OpenStreetMap: osm, Imagery: air }).addTo(map);
  }
  layer = L.layerGroup().addTo(map);
  map.on("click", (e) => { if (selected) place(selected, e.latlng); });
}

async function loadList() {
  const data = await api("/api/campgrounds");
  all = data.campgrounds;
  if (!map) initMap(data.imagery);
  renderList();
}

function renderList() {
  const q = $("#q").value.trim().toLowerCase();
  const st = $("#st").value.trim().toUpperCase();
  const shown = all.filter((c) => (!q || c.name.toLowerCase().includes(q)) && (!st || c.state === st)
    && (!$("#mapsOnly").checked || c.maps > 0) && (!$("#anchoredOnly").checked || c.official >= 3)
    && (!$("#rvOnly").checked || c.rvLeft > 0) && c.left + c.est > 0)
    .sort((a, b) => (b.left + b.est) - (a.left + a.est) || naturalCompare(a.name, b.name));
  $("#cg-count").textContent = `${shown.length} campgrounds; ${shown.reduce((n, c) => n + c.left, 0)} sites still missing, `
    + `${shown.reduce((n, c) => n + c.est, 0)} estimated`;
  $("#cg-list").replaceChildren(...shown.slice(0, 500).map((c) => {
    const li = el("li", { className: cg?.id === c.id ? "active" : "" }, c.name,
      el("small", {}, `${c.state || "?"} · ${c.official}/${c.sites} official · ${c.manual} placed · ${c.est} est · `
        + `${c.left} missing (${c.rvLeft} RV) · ${c.maps} map image(s)`));
    li.addEventListener("click", () => openCg(c.id, true));
    return li;
  }));
}

async function openCg(id, fresh) {
  if (fresh) { fitted = false; selected = null; }
  cg = await api(`/api/campground/${id}`);
  const i = all.findIndex((c) => c.id === id);
  if (i >= 0) all[i] = { ...all[i], ...cg };
  renderList();
  const link = el("a", { href: cg.url, target: "_blank", rel: "noopener" }, "recreation.gov page ↗");
  $("#cg-head").replaceChildren(el("h2", {}, `${cg.name} (${cg.state || "?"})`),
    el("span", { className: "muted" }, `${cg.official} of ${cg.sites} sites official · ${cg.manual} placed by hand · `
      + `${cg.est} estimated · ${cg.left} missing  `), link);
  renderSites();
  renderImages();
}

function renderSites() {
  const todo = cg.siteList.filter((s) => s.bookable && s.pos !== "official").sort((a, b) => naturalCompare(a.site, b.site));
  $("#site-list").replaceChildren(...todo.map((s) => {
    const b = el("button", { type: "button", className: `${s.pos}${s.id === selected ? " selected" : ""}`,
      title: { missing: "No position: click, then click the map", est: "Estimated: click, then click the map to place it exactly",
        manual: "Placed by hand: click to move it, × to remove" }[s.pos] }, shortSite(s.site));
    b.addEventListener("click", () => select(s.id));
    if (s.pos === "manual") {
      const x = el("span", { className: "x", title: "Remove this placement" }, "×");
      x.addEventListener("click", (e) => { e.stopPropagation(); remove(s.id); });
      b.append(x);
    }
    return el("li", {}, b);
  }));
  $("#map").classList.toggle("placing", Boolean(selected));
  layer.clearLayers();
  const pts = [];
  for (const s of cg.siteList) {
    if (s.lat == null) continue;
    const kind = !s.bookable ? "staff" : s.pos;
    const icon = L.divIcon({ className: `dot ${kind}${s.id === selected ? " selected" : ""}`, iconSize: null,
      html: `<span>${s.pos === "est" ? "~" : ""}${shortSite(s.site).replace(/[<&>]/g, "")}</span>` });
    const m = L.marker([s.lat, s.lon], { icon, draggable: kind === "manual", title: `${s.site} (${kind})`,
      zIndexOffset: kind === "official" || kind === "staff" ? 0 : 1000 }).addTo(layer);
    if (kind === "manual") m.on("dragend", () => place(s.id, m.getLatLng(), false));
    if (kind === "est" || kind === "manual") m.on("click", () => select(s.id));
    pts.push([s.lat, s.lon]);
  }
  if (!fitted) {
    if (pts.length) map.fitBounds(pts, { padding: [30, 30], maxZoom: 18 });
    else if (cg.lat != null) map.setView([cg.lat, cg.lon], 16);
    fitted = true;
  }
}

function renderImages() {
  $("#images").replaceChildren(...cg.images.map((im) => {
    const img = el("img", { src: im.url, alt: im.title, loading: "lazy", referrerPolicy: "no-referrer" });
    img.addEventListener("click", () => img.classList.toggle("big"));
    return el("figure", {}, el("figcaption", {}, `${im.map ? "🗺 " : ""}${im.title}`), el("div", { className: "zoom" }, img));
  }));
  if (!cg.images.length) $("#images").append(el("p", { className: "muted" }, "No images for this campground in the export; try its recreation.gov page."));
}

function select(id) {
  selected = selected === id ? null : id;
  renderSites();
}

/** Save a position; then move on to the next site still missing (or estimated), in site-number order. */
async function place(id, latlng, advance = true) {
  await api("/api/place", { campground: cg.id, id, lat: latlng.lat, lon: latlng.lng });
  const order = cg.siteList.filter((s) => s.bookable && s.pos !== "official").sort((a, b) => naturalCompare(a.site, b.site));
  const at = order.findIndex((s) => s.id === id);
  const next = order.slice(at + 1).concat(order.slice(0, at)).find((s) => s.pos === "missing" || s.pos === "est");
  selected = advance && next ? next.id : null;
  await openCg(cg.id, false);
}

async function remove(id) {
  await api("/api/place", { campground: cg.id, id, remove: true });
  await openCg(cg.id, false);
}

for (const id of ["#q", "#st"]) $(id).addEventListener("input", renderList);
for (const id of ["#mapsOnly", "#anchoredOnly", "#rvOnly"]) $(id).addEventListener("change", renderList);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && selected) select(selected); });
loadList().catch((e) => { $("#cg-count").textContent = `Failed: ${e.message}`; });
