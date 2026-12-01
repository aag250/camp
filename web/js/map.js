// Map of the listed campgrounds. Uses the self-hosted Leaflet (window.L, /vendor/leaflet). The only outside
// requests the whole site makes are these OpenStreetMap tiles, fetched by the visitor's browser.
import { bounds, groupByPoint } from "./logic.js";

const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const METERS_PER_MILE = 1609.344;
const HOUSE_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path class="roof" d="M12 2 1 11.5h3V22h6v-6h4v6h6V11.5h3z"/></svg>';

export class CampMap {
  /**
   * container: element for the map; isSelected(ref) -> bool; onToggle(ref, selected) called when the
   * visitor (de)selects a campground on the map.
   */
  constructor(container, { isSelected, onToggle }) {
    const L = window.L;
    this.L = L;
    this.isSelected = isSelected;
    this.onToggle = onToggle;
    this.map = L.map(container, { scrollWheelZoom: false, worldCopyJump: true }).setView([39.5, -98.35], 4);
    L.tileLayer(TILES, { maxZoom: 18, attribution: ATTRIBUTION }).addTo(this.map);
    this.layer = L.layerGroup().addTo(this.map);
    this.originLayer = L.layerGroup().addTo(this.map);
    this.markers = []; // {marker, group}
    container.addEventListener("click", () => this.map.scrollWheelZoom.enable(), { once: true });
  }

  /** Replace markers with the shown campgrounds; origin [lat, lon] or null; radius in miles or null. */
  /** fit: zoom to the markers (false keeps the current view, e.g. while the visitor types a search). */
  show(campgrounds, origin = null, radiusMiles = null, originLabel = "", { fit = true } = {}) {
    const L = this.L;
    this.layer.clearLayers();
    this.originLayer.clearLayers();
    this.markers = [];
    const groups = groupByPoint(campgrounds);
    for (const group of groups) {
      const marker = L.circleMarker([group.lat, group.lon], this.styleFor(group));
      marker.bindTooltip(this.tooltip(group), { direction: "top" });
      marker.bindPopup(() => this.popup(group), { maxWidth: 320 });
      if (group.items.length === 1) {
        marker.on("click", () => {
          const c = group.items[0];
          this.onToggle(c.ref, !this.isSelected(c.ref));
          marker.closePopup();
        });
      }
      marker.addTo(this.layer);
      this.markers.push({ marker, group });
    }
    if (origin) {
      L.marker(origin, {
        icon: L.divIcon({ className: "home-icon", html: HOUSE_SVG, iconSize: [30, 30], iconAnchor: [15, 26] }),
        title: "Your starting point", keyboard: false, zIndexOffset: 1000,
      }).bindTooltip(`Starting point: ${escapeHtml(originLabel || "here")}`).addTo(this.originLayer);
      if (radiusMiles) {
        L.circle(origin, { radius: radiusMiles * METERS_PER_MILE, className: "radius-ring", interactive: false })
          .addTo(this.originLayer);
      }
    }
    const b = bounds(groups.map((g) => [g.lat, g.lon]), origin);
    if (b && fit) this.map.fitBounds(b, { padding: [30, 30], maxZoom: 11 });
    // Leaflet measures the container on creation; it may have been hidden then.
    setTimeout(() => this.map.invalidateSize(), 0);
    return { markers: groups.length, unlocated: campgrounds.filter((c) => c.lat == null).length };
  }

  /** Re-style markers after the selection changed (from the table or the map). */
  refresh() {
    // Leaflet applies `className` only when a path is created, so toggle the classes on the element itself.
    for (const { marker, group } of this.markers) {
      const style = this.styleFor(group);
      marker.setRadius(style.radius);
      const path = marker.getElement();
      if (path) {
        path.classList.toggle("pin-selected", style.className.includes("pin-selected"));
        if (style.className.includes("pin-selected")) marker.bringToFront();
      }
      marker.setTooltipContent(this.tooltip(group));
    }
  }

  styleFor(group) {
    const selected = group.items.filter((c) => this.isSelected(c.ref)).length;
    const provider = group.items[0].provider;
    const many = group.items.length > 1;
    return {
      radius: (selected ? 9 : 6) + (many ? 2 : 0),
      className: `pin pin-${provider}${selected ? " pin-selected" : ""}${many ? " pin-many" : ""}`,
    };
  }

  tooltip(group) {
    const first = group.items[0];
    const dist = first.miles != null ? ` · ${Math.round(first.miles)} mi` : "";
    if (group.items.length === 1) {
      return `${escapeHtml(first.name)}${dist}${this.isSelected(first.ref) ? " · selected" : " · click to select"}`;
    }
    return `${group.items.length} campgrounds here${dist} · click for the list`;
  }

  popup(group) {
    const box = document.createElement("div");
    box.className = "map-popup";
    for (const c of group.items) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = this.isSelected(c.ref);
      input.addEventListener("change", () => this.onToggle(c.ref, input.checked));
      label.append(input, ` ${c.name}`, c.sites != null ? ` (${c.sites} sites)` : "");
      box.append(label);
    }
    return box;
  }
}

/** Badge text: some campgrounds name sites "Site: 01"; the badge only needs "01". */
export function shortSite(name) {
  return String(name ?? "").replace(/^\s*site\s*:?\s*/i, "") || String(name ?? "");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
}

/**
 * Step 3: one campground's sites at their own coordinates, coloured by length band. rows: decoded site rows with
 * lat / lon; onPick(row) when a dot is clicked. Site numbers are on the dots once zoomed in enough to read them.
 */
export class SiteMap {
  constructor(container, { onPick }) {
    const L = window.L;
    this.L = L;
    this.onPick = onPick;
    this.map = L.map(container, { scrollWheelZoom: false, maxZoom: 19, zoomSnap: 0.25, zoomDelta: 0.5 });
    L.tileLayer(TILES, { maxZoom: 19, attribution: ATTRIBUTION }).addTo(this.map);
    this.layer = L.layerGroup().addTo(this.map);
    this.legend = L.control({ position: "topright" });
    this.legend.onAdd = () => L.DomUtil.create("div", "site-legend");
    this.legend.addTo(this.map);
    const labels = () => container.classList.toggle("labels-off", this.map.getZoom() < 16);
    this.map.on("zoomend", labels);
    container.addEventListener("click", () => this.map.scrollWheelZoom.enable(), { once: true });
    this.fitted = false;
    this.labels = labels;
  }

  /**
   * all: every site of the campground; shown: the rows the table lists (a Set). Listed sites are coloured by
   * lengthKey; the rest are drawn as uncoloured outlines underneath, so neighbours stay visible. Returns
   * {placed, listed}: sites drawn, and how many of them are listed.
   */
  show(all, shown, lengthKey, { band, bands, unknown, label }) {
    const L = this.L;
    this.layer.clearLayers();
    const placed = all.filter((r) => r.lat != null && r.lon != null);
    const value = (r) => (r[lengthKey] > 0 ? r[lengthKey] : 0);
    // draw order: filtered-out sites first (underneath), then listed ones shortest to longest (longest on top)
    const rank = (r) => (shown.has(r) ? 1 + value(r) : 0);
    placed.sort((a, b) => rank(a) - rank(b));
    let listed = 0;
    placed.forEach((r, i) => {
      const on = shown.has(r);
      if (on) listed++;
      const b = band(r[lengthKey]);
      // the site number sits on the badge; zoomed out, badges shrink to plain dots (CSS .labels-off)
      const icon = L.divIcon({
        className: on ? "site-dot" : "site-dot site-off", iconSize: null,
        html: `<span class="${on ? b.cls : "band-off"}">${escapeHtml(shortSite(r.site))}</span>`,
      });
      const length = `${escapeHtml(label)}: ${r[lengthKey] > 0 ? `${r[lengthKey]} ft` : "not listed"}`;
      const marker = L.marker([r.lat, r.lon], { icon, title: `Site ${r.site}${on ? "" : " (hidden by filters)"}`,
        riseOnHover: true, zIndexOffset: i })
        .bindPopup(`<b>Site ${escapeHtml(r.site)}</b><br>${length}${on ? "" : "<br><i>Hidden by the filters</i>"}`)
        .addTo(this.layer);
      if (on) marker.on("click", () => this.onPick(r));
    });
    const used = new Set(placed.filter((r) => shown.has(r)).map((r) => band(r[lengthKey])));
    const off = placed.length > listed ? [{ cls: "band-off", label: "hidden by filters" }] : [];
    this.legend.getContainer().innerHTML = `<b>${escapeHtml(label)}</b>`
      + [...bands, ...(used.has(unknown) ? [unknown] : []), ...off]  // fixed buckets: the full scale everywhere
        .map((b) => `<div><i class="${b.cls}"></i>${escapeHtml(b.label)}</div>`).join("");
    if (!this.fitted && placed.length) {
      this.map.fitBounds(placed.map((r) => [r.lat, r.lon]), { padding: [16, 16], maxZoom: 18 });
      this.fitted = true;
    }
    this.labels();
    return { placed: placed.length, listed };
  }

  /** Leaflet measures its container when created; call after the container becomes visible. */
  resize() { this.map.invalidateSize(); }
}
