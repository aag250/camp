// Pure functions: no DOM, no fetch. Mirrors campinfo/templates.py (select, fitting) and campinfo/geo.py.
// Tested by web/test/logic.test.mjs, including parity with the Python CLI on the same data.

export const EARTH_RADIUS_MILES = 3958.8;

/** Decode a provider's catalog.json into objects. */
export function decodeCatalog(provider, json) {
  const ix = Object.fromEntries(json.columns.map((c, i) => [c, i]));
  return json.rows.map((r) => {
    const lengths = r[ix.lengths];
    return {
      provider,
      id: String(r[ix.id]),
      ref: `${provider}:${r[ix.id]}`,
      name: r[ix.name],
      state: r[ix.state] || "",
      lat: r[ix.lat] ?? null,
      lon: r[ix.lon] ?? null,
      sites: r[ix.sites] ?? null,
      // null = never measured; otherwise [[feet, count], ...] longest first
      lengths: lengths == null ? null : lengths.map(([ft, n]) => [Number(ft), Number(n)]),
      // same, counting only sites that may take RVs; null = no site details (or data from before feat-6)
      rvSites: ix.rvSites == null ? null : r[ix.rvSites] ?? null,
      rvLengths: ix.rvLengths == null || r[ix.rvLengths] == null ? null
        : r[ix.rvLengths].map(([ft, n]) => [Number(ft), Number(n)]),
    };
  });
}

/**
 * The catalog as seen by someone with an RV or trailer: counts and lengths cover only sites that may take one
 * (tent-only, walk-in, cabin... left out), and campgrounds with none are dropped. Campgrounds without RV counts
 * keep their totals (unknown is kept, not guessed).
 */
export function rvCatalog(catalog) {
  return catalog
    .filter((c) => c.rvSites !== 0)
    .map((c) => (c.rvSites == null ? c : { ...c, sites: c.rvSites, lengths: c.rvLengths ?? [] }));
}

/** Bookable sites that fit `minLength` feet; null if the campground was never measured. */
export function fitting(cg, minLength) {
  if (cg.lengths == null) return null;
  return cg.lengths.reduce((sum, [ft, n]) => (ft >= minLength ? sum + n : sum), 0);
}

export function maxLength(cg) {
  return cg.lengths && cg.lengths.length ? Math.max(...cg.lengths.map(([ft]) => ft)) : null;
}

/**
 * Same rules as `campinfo campgrounds`: min sites counts all bookable sites, min length needs at least one
 * site that fits, and unknown counts / lengths (null) are kept rather than guessed.
 */
export function select(catalog, { minSites = 0, minLength = 0, providers = null, states = null } = {}) {
  return catalog.filter((c) => {
    if (providers && providers.length && !providers.includes(c.provider)) return false;
    if (states && states.length && !states.includes(c.state)) return false;
    if (minSites && c.sites != null && c.sites < minSites) return false;
    if (minLength) {
      const fit = fitting(c, minLength);
      if (fit != null && fit < 1) return false;
    }
    return true;
  });
}

export function miles([lat1, lon1], [lat2, lon2]) {
  const rad = (d) => (d * Math.PI) / 180;
  const h = Math.sin(rad(lat2 - lat1) / 2) ** 2
    + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * EARTH_RADIUS_MILES * Math.asin(Math.sqrt(h));
}

/**
 * "93720", "93720-1234", "lat,lon", or a street address / place name.
 * -> {kind: "zip", zip} | {kind: "point", point} | {kind: "address", query}; throws on anything else.
 */
export function parseOrigin(text) {
  const t = String(text).trim();
  let m = t.match(/^(\d{5})(?:-\d{4})?$/);
  if (m) return { kind: "zip", zip: m[1] };
  m = t.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (m) {
    const lat = Number(m[1]);
    const lon = Number(m[2]);
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) throw new Error(`coordinates out of range: ${t}`);
    return { kind: "point", point: [lat, lon] };
  }
  if (/[a-z]/i.test(t) && t.length >= 3 && t.length <= 200) return { kind: "address", query: t.replace(/\s+/g, " ") };
  throw new Error(`enter an address, a 5-digit ZIP or "lat,lon", got "${t}"`);
}

/**
 * Add .miles to each campground (null without coordinates), drop those beyond maxMiles, and sort.
 * sort: "distance" | "name" | "state" | "fit" | "sites"
 */
export function arrange(list, { origin = null, maxMiles = null, sort = "state", minLength = 0 } = {}) {
  let out = list.map((c) => ({
    ...c,
    miles: origin && c.lat != null ? miles(origin, [c.lat, c.lon]) : null,
    fit: minLength ? fitting(c, minLength) : null,
    max: maxLength(c),
  }));
  if (origin && maxMiles != null) out = out.filter((c) => c.miles != null && c.miles <= maxMiles);
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" })
    || a.provider.localeCompare(b.provider) || Number(a.id) - Number(b.id);
  // campgrounds without a state go last (localeCompare would sort a "~" placeholder before letters)
  const byState = (a, b) => (!a.state - !b.state) || a.state.localeCompare(b.state) || byName(a, b);
  const nullsLast = (key, desc) => (a, b) => {
    const x = a[key];
    const y = b[key];
    if (x == null && y == null) return byName(a, b);
    if (x == null) return 1;
    if (y == null) return -1;
    return (desc ? y - x : x - y) || byName(a, b);
  };
  const sorters = {
    distance: nullsLast("miles", false),
    name: byName,
    state: byState,
    fit: nullsLast("fit", true),
    sites: nullsLast("sites", true),
  };
  return out.sort(sorters[sort] || byState);
}

/** Decode one sites/<STATE>.json table for a campground into objects keyed by column name. */
export function decodeSites(json, id) {
  const rows = json.campgrounds[id] || [];
  return rows.map((r) => Object.fromEntries(json.columns.map((c, i) => [c, r[i]])));
}

/** Non-bookable (staff / host) sites of a campground, positions only: [{site, lat, lon, mapX, mapY, pos}]. */
export function decodeUnbookable(json, id) {
  return ((json.unbookable || {})[id] || [])
    .map(([site, lat, lon, mapX = null, mapY = null, pos = null]) => ({ site, lat, lon, mapX, mapY, pos }));
}

export function naturalCompare(a, b) {
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
}

/** RFC 4180 CSV. */
export function toCsv(columns, rows) {
  const cell = (v) => {
    const s = v == null ? "" : String(v);
    return /[",\n\r]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  return [columns, ...rows].map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n";
}

/**
 * Group campgrounds that share a coordinate (ReserveCalifornia has one point per park) into one map marker.
 * -> [{lat, lon, items: [campground, ...]}], skipping campgrounds without coordinates.
 */
export function groupByPoint(list) {
  const groups = new Map();
  for (const c of list) {
    if (c.lat == null || c.lon == null) continue;
    const key = `${c.lat.toFixed(5)},${c.lon.toFixed(5)}`;
    if (!groups.has(key)) groups.set(key, { lat: c.lat, lon: c.lon, items: [] });
    groups.get(key).items.push(c);
  }
  return [...groups.values()];
}

/** [[south, west], [north, east]] covering all points (and the origin), or null if there are none. */
export function bounds(points, origin = null) {
  const all = origin ? [...points, origin] : points;
  if (!all.length) return null;
  const lats = all.map((p) => p[0]);
  const lons = all.map((p) => p[1]);
  return [[Math.min(...lats), Math.min(...lons)], [Math.max(...lats), Math.max(...lons)]];
}

/** Ascending comparison for table cells: numbers numerically, text naturally; empty (null/"") always last. */
export function compareCells(a, b) {
  const empty = (v) => v == null || v === "";
  if (empty(a) || empty(b)) return empty(a) - empty(b);
  if (typeof a === "number" && typeof b === "number") return a - b;
  return naturalCompare(a, b);
}

/** Stable sort of row objects by `key`; dir "asc" | "desc". Empty values stay last either way.
 * then: tie-breakers, [[key, dir], ...], applied in order (same rules). */
export function sortRows(rows, key, dir = "asc", then = []) {
  const keys = [[key, dir], ...then.filter(([k]) => k !== key)];
  const cmp = (a, b, [k, d]) => {
    const x = a[k];
    const y = b[k];
    const emptyX = x == null || x === "";
    const emptyY = y == null || y === "";
    if (emptyX || emptyY) return emptyX - emptyY;
    return (d === "desc" ? -1 : 1) * compareCells(x, y);
  };
  return rows
    .map((r, i) => [r, i])
    .sort(([a, i], [b, j]) => {
      for (const k of keys) {
        const c = cmp(a, b, k);
        if (c) return c;
      }
      return i - j;
    })
    .map(([r]) => r);
}

/**
 * One column's filter text -> predicate(value). Empty text matches everything.
 * Numbers: ">=30", ">30", "<=40", "<40", "=35", "30-40" (inclusive), or a bare number (= exactly).
 * Text: case-insensitive "contains"; "!text" means "doesn't contain"; "=text" means exactly.
 * A numeric filter on a column that holds text falls back to the text rules.
 */
export function parseFilter(text) {
  const t = String(text ?? "").trim();
  if (!t) return () => true;
  const num = t.match(/^(>=|<=|>|<|=)?\s*(-?\d+(?:\.\d+)?)$/);
  const range = t.match(/^(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)$/);
  const textMatch = textFilter(t);
  if (range) {
    const lo = Number(range[1]);
    const hi = Number(range[2]);
    return (v) => (typeof v === "number" ? v >= Math.min(lo, hi) && v <= Math.max(lo, hi) : textMatch(v));
  }
  if (num) {
    const n = Number(num[2]);
    const ops = { ">=": (v) => v >= n, "<=": (v) => v <= n, ">": (v) => v > n, "<": (v) => v < n, "=": (v) => v === n };
    const op = ops[num[1] || "="];
    return (v) => (typeof v === "number" ? op(v) : textMatch(v));
  }
  return textMatch;
}

function textFilter(t) {
  const lower = (v) => (v == null ? "" : String(v)).toLowerCase();
  if (t.startsWith("!")) {
    const needle = t.slice(1).trim().toLowerCase();
    return (v) => !lower(v).includes(needle);
  }
  if (t.startsWith("=")) {
    const needle = t.slice(1).trim().toLowerCase();
    return (v) => lower(v) === needle;
  }
  const needle = t.toLowerCase();
  return (v) => lower(v).includes(needle);
}

/** Keep rows matching every column filter: filters = {columnKey: text}. */
export function filterRows(rows, filters) {
  const preds = Object.entries(filters || {}).filter(([, t]) => String(t ?? "").trim())
    .map(([k, t]) => [k, parseFilter(t)]);
  return preds.length ? rows.filter((r) => preds.every(([k, p]) => p(r[k]))) : rows;
}

/** Lowercase letters and digits only: accents stripped ("Año" -> "ano"), "&" -> "and", punctuation dropped. */
export function searchKey(text) {
  return String(text ?? "")
    .normalize("NFD").replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

/**
 * Permissive campground-name search: case, accents, punctuation and spacing don't matter, and every word of
 * the query just has to appear somewhere in the name (any order, partial words fine). Empty query matches all.
 */
export function matchesSearch(name, query) {
  const words = searchKey(query).split(" ").filter(Boolean);
  if (!words.length) return true;
  const compact = searchKey(name).replace(/ /g, "");
  return words.every((w) => compact.includes(w));
}

// Copy of campinfo/rv.py's type rules, for site data exported before the "rv" column existed.
// CI (tools/web_golden.py + web/test) checks these give the same answer as Python for every exported type.
const NO_RV_TYPE = /\b(tent|walk|hike|bike|boat|cabin|yurt|cottage|lodge|shelter|picnic|parking|mooring|anchorage|lookout|ball field|day ?use|dailyuse|floating|environmental|dorm|hostel|hut|tipi|teepee)\b/i;
const RV_TYPE = /\b(standard|rv|electric|hook ?up|equestrian)\b/i;

/** "No" (doesn't take RVs), "Yes", or "" (unknown). Uses the exported verdict when there is one. */
export function rvAllowed(row) {
  if (row.rv === "Yes" || row.rv === "No") return row.rv;
  return rvFromType(row.type);
}

export function rvFromType(type) {
  if (NO_RV_TYPE.test(type || "")) return "No";
  if (RV_TYPE.test(type || "")) return "Yes";
  return "";
}

// Photo hosts the page may load images from (keep in sync with img-src in vercel.json).
export const PHOTO_HOSTS = ["https://cdn.recreation.gov/", "https://www.reservecalifornia.com/images/"];

/** Full photo URL from a provider's photoBase and a site's stored path; null unless both look right. */
export function photoUrl(base, path) {
  if (!base || !path || !PHOTO_HOSTS.includes(base)) return null;
  if (!/^[\w\-./]+\.(webp|jpe?g|png)$/i.test(path) || path.includes("..") || path.startsWith("/")) return null;
  return base + path;
}

/**
 * Google Maps driving-directions link (a plain link the visitor follows; the page sends no request).
 * origin: what the visitor typed in Near (address, ZIP or "lat,lon"); dest: [lat, lon]. null if either is missing.
 * Uses the documented Maps URLs format: https://developers.google.com/maps/documentation/urls/get-started
 */
export function directionsUrl(origin, dest) {
  const from = String(origin ?? "").trim();
  if (!from || !dest || dest[0] == null || dest[1] == null) return null;
  const params = new URLSearchParams({
    api: "1", origin: from, destination: `${dest[0]},${dest[1]}`, travelmode: "driving",
  });
  return `https://www.google.com/maps/dir/?${params}`;
}

// Step 3 site map: driveway length only (no fallback to other lengths), in fixed buckets, red = short to
// green = long; 0 / missing is "not listed". Colours live in styles.css (.band-*): the CSP
// (style-src 'self') blocks inline style attributes.
export const LENGTH_BANDS = [
  { min: 50, cls: "band-50", label: "50+ ft" },
  { min: 45, cls: "band-45", label: "45–49" },
  { min: 40, cls: "band-40", label: "40–44" },
  { min: 35, cls: "band-35", label: "35–39" },
  { min: 30, cls: "band-30", label: "30–34" },
  { min: 25, cls: "band-25", label: "25–29" },
  { min: 20, cls: "band-20", label: "20–24" },
  { min: 0, cls: "band-0", label: "19 and under" },
];
export const UNKNOWN_BAND = { min: null, cls: "band-unknown", label: "not listed" };

/** The band for a length in feet; UNKNOWN_BAND when there's no positive number. */
export function lengthBand(feet) {
  if (typeof feet !== "number" || !(feet > 0)) return UNKNOWN_BAND;
  return LENGTH_BANDS.find((b) => feet >= b.min);
}

/**
 * Saved campground lists (a file, or one entry in this browser's storage). The search is kept as the page's
 * query string, so loading re-runs it; campgrounds as refs ("us:232769") with names for people reading the file.
 */
export const LIST_FORMAT = "campinfo-list";
export const MAX_LIST_CAMPGROUNDS = 1000;

export function makeList(name, criteria, campgrounds, saved = new Date()) {
  return {
    format: LIST_FORMAT, version: 1, name: String(name || "").trim().slice(0, 80) || "Campgrounds",
    saved: saved.toISOString(), criteria: String(criteria || ""),
    campgrounds: campgrounds.map((c) => ({ ref: c.ref, name: c.name, state: c.state || "" })),
  };
}

/** Check a list read from a file or storage; returns {name, saved, criteria, refs} or throws with a reason. */
export function parseList(input) {
  let doc = input;
  if (typeof input === "string") {
    try { doc = JSON.parse(input); } catch { throw new Error("not a saved campground list (it isn't JSON)"); }
  }
  if (!doc || typeof doc !== "object" || doc.format !== LIST_FORMAT) throw new Error("not a saved campground list");
  if (doc.version !== 1) throw new Error(`saved by a newer version of this page (format ${doc.version})`);
  if (!Array.isArray(doc.campgrounds)) throw new Error("the list has no campgrounds");
  const refs = [...new Set(doc.campgrounds.map((c) => c?.ref).filter((r) => typeof r === "string" && /^(us|ca):\d{1,12}$/.test(r)))];
  if (!refs.length) throw new Error("the list has no campgrounds");
  if (refs.length > MAX_LIST_CAMPGROUNDS) throw new Error(`too many campgrounds (${refs.length}; at most ${MAX_LIST_CAMPGROUNDS})`);
  const criteria = typeof doc.criteria === "string" && doc.criteria.length <= 2000 ? doc.criteria.replace(/^\?/, "") : "";
  return { name: String(doc.name || "Campgrounds").slice(0, 80), saved: String(doc.saved || ""), criteria, refs };
}

/** A safe file name for a list: "Tahoe trip" -> "Tahoe-trip.campgrounds.json". */
export function listFileName(name) {
  const base = String(name || "").normalize("NFKD").replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "-").slice(0, 60);
  return `${base || "campgrounds"}.campgrounds.json`;
}
