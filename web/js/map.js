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

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
}
