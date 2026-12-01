// Address -> [lat, lon] with OpenStreetMap's Nominatim, called from the visitor's browser (like the map tiles).
// Follows https://operations.osmfoundation.org/policies/nominatim/: one request per search (never per
// keystroke), at most one per second, results cached for the session, attribution shown on the page.
const ENDPOINT = "https://nominatim.openstreetmap.org/search";
const MIN_GAP_MS = 1100;
const CACHE_KEY = "campinfo.geocode.v1";
let lastRequest = 0;

function cache() {
  try {
    return JSON.parse(sessionStorage.getItem(CACHE_KEY) || "{}");
  } catch {
    return {};
  }
}

/** -> {point: [lat, lon], label} ; throws a readable Error if nothing matches or the lookup fails. */
export async function geocode(query) {
  const key = query.trim().toLowerCase();
  const hit = cache()[key];
  if (hit) return hit;
  const wait = lastRequest + MIN_GAP_MS - Date.now();
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  lastRequest = Date.now();
  const url = `${ENDPOINT}?${new URLSearchParams({ q: query, format: "jsonv2", limit: "1", countrycodes: "us" })}`;
  let results;
  try {
    const r = await fetch(url, { headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    results = await r.json();
  } catch (e) {
    throw new Error(`Couldn't look up that address (${e.message}). Try a ZIP code or "lat,lon" instead.`);
  }
  if (!results.length) throw new Error(`No US match for "${query}". Try adding the city and state, or use a ZIP code.`);
  const found = { point: [Number(results[0].lat), Number(results[0].lon)], label: results[0].display_name };
  try {
    sessionStorage.setItem(CACHE_KEY, JSON.stringify({ ...cache(), [key]: found }));
  } catch { /* storage full or disabled: just don't cache */ }
  return found;
}
