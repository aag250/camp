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
    followSize(this.map, container);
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

/** Keep a Leaflet map sized to its box (the layout setting and the list's resize grip change it). */
function followSize(map, container) {
  if (!("ResizeObserver" in window)) return;
  let frame = 0;
  new ResizeObserver(() => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => map.invalidateSize());
  }).observe(container);
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
}

/**
 * Step 3: one campground's sites at their own coordinates, coloured by length band. rows: decoded site rows with
 * lat / lon; onPick(row) when a dot is clicked. Site numbers are on the dots once zoomed in enough to read them.
 */
const POS_NOTE = {
  est: "Approximate position: recreation.gov doesn't give one, so it's halfway between its neighbouring site numbers.",
  manual: "Position placed by hand from the campground's own map (recreation.gov's is missing or out of date).",
};

export class SiteMap {
  /**
   * image: URL of the campground's own map (ReserveCalifornia). Then the map is that picture, not OpenStreetMap
   * (Leaflet's CRS.Simple: one unit = one image pixel) and sites sit at their mapX / mapY pixels; else at lat / lon.
   */
  constructor(container, { onPick, image = null }) {
    const L = window.L;
    this.L = L;
    this.onPick = onPick;
    this.image = image;
    if (image) {
      this.map = L.map(container, { crs: L.CRS.Simple, scrollWheelZoom: false, minZoom: -3, maxZoom: 2, zoomSnap: 0.25,
        zoomDelta: 0.5 });
      // pixel (x, y) from the top-left corner -> [lat, lng] = [-y, x]
      this.pointOf = (r) => (r.mapX != null && r.mapY != null ? [-r.mapY, r.mapX] : null);
      this.loadImage(image);
    } else {
      this.map = L.map(container, { scrollWheelZoom: false, maxZoom: 19, zoomSnap: 0.25, zoomDelta: 0.5 });
      L.tileLayer(TILES, { maxZoom: 19, attribution: ATTRIBUTION }).addTo(this.map);
      this.pointOf = (r) => (r.lat != null && r.lon != null ? [r.lat, r.lon] : null);
    }
    this.layer = L.layerGroup().addTo(this.map);
    this.legend = L.control({ position: "topright" });
    this.legend.onAdd = () => L.DomUtil.create("div", "site-legend");
    this.legend.addTo(this.map);
    // numbers on the badges once zoomed in enough to read them (the image maps are small: from about life size)
    const minZoom = image ? -0.5 : 16;
    const labels = () => container.classList.toggle("labels-off", this.map.getZoom() < minZoom);
    this.map.on("zoomend", labels);
    container.addEventListener("click", () => this.map.scrollWheelZoom.enable(), { once: true });
    this.fitted = false;
    this.labels = labels;
    this.byId = new Map();  // campsite_id -> marker (listed sites)
    followSize(this.map, container);
  }

  /** bug-12: ring the picked site's badge (null: none); pan: bring it into view if it's outside. */
  highlight(id, { pan = false } = {}) {
    for (const [key, m] of this.byId) {
      const on = key === id;
      m.getElement()?.classList.toggle("site-picked", on);
      m.setZIndexOffset(on ? 100000 : m.options.baseZ);
      if (on && pan && !this.map.getBounds().pad(-0.1).contains(m.getLatLng())) this.map.panTo(m.getLatLng());
    }
  }

  /** The campground map picture, sized once it has loaded; the view then frames the whole picture. */
  loadImage(url) {
    const L = this.L;
    const img = new Image();
    img.referrerPolicy = "no-referrer";
    img.onload = () => {
      const b = [[-img.naturalHeight, 0], [0, img.naturalWidth]];
      L.imageOverlay(url, b, { attribution: "Map: California State Parks", className: "site-map-image" })
        .addTo(this.map).bringToBack();
      this.map.setMaxBounds(L.latLngBounds(b).pad(0.25));
      this.map.fitBounds(b, { padding: [4, 4] });
      this.fitted = true;
      this.labels();
    };
    img.onerror = () => this.map.getContainer().classList.add("image-failed");  // dots stay, on a blank background
    img.src = url;
  }

  /** Whether a site row has a position on this map. */
  placed(r) { return this.pointOf(r) != null; }

  /**
   * items: [{r, kind}] for every site with a position. kind: "on" (listed in the table: coloured by lengthKey),
   * "short" (valid, only shorter than the rig: white, solid border), "off" (filtered out: grey, dashed) or
   * "unbookable" (staff / host site: grey, dashed). Returns the number drawn.
   */
  show(items, lengthKey, { band, bands, unknown, label, rig }) {
    const L = this.L;
    this.layer.clearLayers();
    this.byId.clear();
    const placed = items.filter(({ r }) => this.placed(r));
    const value = (r) => (r[lengthKey] > 0 ? r[lengthKey] : 0);
    // draw order: greyed sites underneath, then too-short, then listed shortest to longest (longest on top)
    const rank = ({ r, kind }) => ({ unbookable: 0, off: 0, short: 1 })[kind] ?? 2 + value(r);
    placed.sort((a, b) => rank(a) - rank(b));
    const length = (r) => `${escapeHtml(label)}: ${r[lengthKey] > 0 ? `${r[lengthKey]} ft` : "not listed"}`;
    const NOTE = {
      short: (r) => `${length(r)}<br><i>Shorter than ${rig} ft (fits ${r.fit ?? "?"} ft)</i>`,
      off: (r) => `${length(r)}<br><i>Hidden by the filters</i>`,
      unbookable: () => "<i>Not bookable (staff or host site)</i>",
    };
    placed.forEach(({ r, kind }, i) => {
      const cls = kind === "on" ? band(r[lengthKey]).cls : kind === "short" ? "band-short" : "band-off";
      // positions recreation.gov doesn't have: estimated ("~", dotted border) or placed by hand from its map
      const est = r.pos === "est";
      const icon = L.divIcon({
        className: `site-dot site-${kind}${est ? " site-est" : ""}`, iconSize: null,
        html: `<span class="${cls}">${est ? "~" : ""}${escapeHtml(shortSite(r.site))}</span>`,
      });
      const where = POS_NOTE[r.pos] ? `<br><i>${POS_NOTE[r.pos]}</i>` : "";
      const marker = L.marker(this.pointOf(r), { icon, title: `Site ${r.site}`, riseOnHover: true, zIndexOffset: i, baseZ: i })
        .bindPopup(`<b>Site ${escapeHtml(r.site)}</b><br>${kind === "on" ? length(r) : NOTE[kind](r)}${where}`)
        .addTo(this.layer);
      if (kind === "on") marker.on("click", () => this.onPick(r));
      if (r.campsite_id != null) this.byId.set(String(r.campsite_id), marker);
    });
    const kinds = new Set(placed.map((x) => x.kind));
    const used = new Set(placed.filter((x) => x.kind === "on").map(({ r }) => band(r[lengthKey])));
    const extra = [
      ...(used.has(unknown) ? [unknown] : []),
      ...(placed.some(({ r }) => r.pos === "est") ? [{ cls: "band-short dotted", label: "~ approximate position" }] : []),
      ...(kinds.has("short") ? [{ cls: "band-short", label: `shorter than ${rig} ft` }] : []),
      ...(kinds.has("off") || kinds.has("unbookable")
        ? [{ cls: "band-off dashed", label: kinds.has("unbookable") ? "filtered out / not bookable" : "filtered out" }] : []),
    ];
    this.legend.getContainer().innerHTML = `<b>${escapeHtml(label)}</b>`
      + [...bands, ...extra]  // fixed buckets: the full scale on every campground
        .map((b) => `<div><i class="${b.cls}"></i>${escapeHtml(b.label)}</div>`).join("");
    if (!this.fitted && placed.length) {
      // an image map frames its picture when that loads (loadImage); until then, or if it fails, the sites
      this.map.fitBounds(placed.map(({ r }) => this.pointOf(r)), { padding: [16, 16], maxZoom: this.image ? 1 : 18 });
      this.fitted = !this.image;
    }
    this.labels();
    return placed.length;
  }

  /** Leaflet measures its container when created; call after the container becomes visible. */
  resize() { this.map.invalidateSize(); }
}
