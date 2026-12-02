// Run: node --test 'web/test/*.test.mjs'   (CI sets DATA_DIR and GOLDEN for the parity tests; see .github/workflows/ci.yml)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

import {
  arrange, decodeCatalog, decodeSites, fitting, maxLength, miles, naturalCompare, parseOrigin, rvAllowed, rvCatalog,
  select, toCsv,
} from "../js/logic.js";

const cg = (id, sites, lengths, extra = {}) => ({
  provider: "us", id: String(id), ref: `us:${id}`, name: `CG${id}`, state: "CA", lat: 37, lon: -119,
  sites, lengths, ...extra,
});

test("fitting counts sites at or above the length; null when unmeasured", () => {
  const c = cg(1, 10, [[45, 3], [30, 5], [20, 2]]);
  assert.equal(fitting(c, 30), 8);
  assert.equal(fitting(c, 46), 0);
  assert.equal(fitting(cg(2, null, null), 30), null);
  assert.equal(maxLength(c), 45);
  assert.equal(maxLength(cg(3, 0, [])), null);
});

test("select: min sites counts all sites, min length needs one that fits, unknowns kept", () => {
  const list = [
    cg(1, 100, [[45, 1], [20, 99]]),           // many sites, one long one
    cg(2, 1, [[45, 1]]),                       // single long site
    cg(3, 10, [[25, 10]]),                     // all short
    cg(4, null, null, { provider: "ca", ref: "ca:4" }),
  ];
  const refs = (c) => select(list, c).map((x) => x.ref);
  assert.deepEqual(refs({ minSites: 2, minLength: 40 }), ["us:1", "ca:4"]);
  assert.deepEqual(refs({ minLength: 40 }), ["us:1", "us:2", "ca:4"]);
  assert.deepEqual(refs({ providers: ["ca"] }), ["ca:4"]);
  assert.deepEqual(refs({ states: ["NY"] }), []);
});

test("parseOrigin", () => {
  assert.deepEqual(parseOrigin("93720"), { kind: "zip", zip: "93720" });
  assert.deepEqual(parseOrigin("93720-1234"), { kind: "zip", zip: "93720" });
  assert.deepEqual(parseOrigin(" 40.5, -121.5 "), { kind: "point", point: [40.5, -121.5] });
  assert.deepEqual(parseOrigin("  1600 Pennsylvania Ave  NW, Washington DC "),
    { kind: "address", query: "1600 Pennsylvania Ave NW, Washington DC" });
  assert.deepEqual(parseOrigin("Fresno"), { kind: "address", query: "Fresno" });
  for (const bad of ["9372", "91,0", "40,-200", "12", "", "x".repeat(201)]) assert.throws(() => parseOrigin(bad), bad);
});

test("miles: LAX to JFK is about 2,475", () => {
  assert.ok(Math.abs(miles([33.9425, -118.4081], [40.6398, -73.7789]) - 2475) < 10);
});

test("arrange: distance filter and sorts (nulls last)", () => {
  const list = [cg(1, 5, [[30, 5]], { lat: 37.5, name: "B" }), cg(2, 50, [[40, 1]], { lat: 37.1, name: "A" }),
    cg(3, 9, null, { lat: null, lon: null, name: "C" })];
  const o = [37, -119];
  assert.deepEqual(arrange(list, { origin: o, sort: "distance" }).map((x) => x.id), ["2", "1", "3"]);
  assert.deepEqual(arrange(list, { origin: o, maxMiles: 20 }).map((x) => x.id), ["2"]);
  assert.deepEqual(arrange(list, { sort: "sites" }).map((x) => x.id), ["2", "3", "1"]);
  assert.deepEqual(arrange(list, { sort: "fit", minLength: 30 }).map((x) => x.id), ["1", "2", "3"]);
  assert.deepEqual(arrange(list, { sort: "name" }).map((x) => x.name), ["A", "B", "C"]);
});

test("decodeSites and helpers", () => {
  const json = { columns: ["site", "fit"], campgrounds: { 7: [["A1", 40], ["A10", null]] } };
  assert.deepEqual(decodeSites(json, "7"), [{ site: "A1", fit: 40 }, { site: "A10", fit: null }]);
  assert.deepEqual(decodeSites(json, "8"), []);
  assert.deepEqual(["A10", "A2", "a1"].sort(naturalCompare), ["a1", "A2", "A10"]);
  assert.equal(toCsv(["a", "b"], [["x,y", 'q"'], [null, 3]]), 'a,b\r\n"x,y","q"""\r\n,3\r\n');
});

const DATA_DIR = process.env.DATA_DIR;
const GOLDEN = process.env.GOLDEN;

test("parity with the Python CLI on exported data", { skip: !(DATA_DIR && GOLDEN) && "needs DATA_DIR and GOLDEN" }, async () => {
  const read = (p) => JSON.parse(readFileSync(join(DATA_DIR, p), "utf8"));
  const golden = JSON.parse(readFileSync(GOLDEN, "utf8"));
  const meta = read("meta.json");
  const catalog = Object.keys(meta.providers).flatMap((p) => decodeCatalog(p, read(`${p}/catalog.json`)));
  for (const { criteria, refs } of golden.cases) {
    assert.deepEqual(select(catalog, criteria).map((c) => c.ref).sort(), refs, JSON.stringify(criteria));
  }
  const zip = read(`zips/${golden.zip.slice(0, 2)}.json`)[golden.zip];
  assert.deepEqual(zip, golden.origin, "ZIP centroid");
  for (const [ref, d] of Object.entries(golden.distances)) {
    const c = catalog.find((x) => x.ref === ref);
    assert.ok(Math.abs(miles(zip, [c.lat, c.lon]) - d) < 1e-6, ref);
  }
  // the browser's RV type rules agree with campinfo/rv.py for every exported site type
  const { rvFromType } = await import("../js/logic.js");
  for (const [type, verdict] of Object.entries(golden.rvTypes)) assert.equal(rvFromType(type), verdict, type);
  // feat-6: the catalog's RV counts are what step 3 shows with "RV sites only"
  for (const c of catalog.filter((x) => x.rvSites != null).slice(0, 50)) {
    const rows = decodeSites(read(`${c.provider}/sites/${c.state || "XX"}.json`), c.id);
    assert.equal(rows.filter((r) => rvAllowed(r) !== "No").length, c.rvSites, c.ref);
  }
  // every catalog row with sites has a site table in its state's file
  for (const c of catalog.filter((x) => x.sites > 0).slice(0, 50)) {
    const file = read(`${c.provider}/sites/${c.state || "XX"}.json`);
    assert.ok(decodeSites(file, c.id).length > 0, c.ref);
  }
});

test("groupByPoint merges campgrounds at the same coordinate and skips unlocated ones", async () => {
  const { groupByPoint, bounds } = await import("../js/logic.js");
  const list = [
    cg(1, 5, null, { lat: 37.0213, lon: -119.66804 }),
    cg(2, 5, null, { lat: 37.02130000001, lon: -119.66804 }),  // same park point
    cg(3, 5, null, { lat: 38, lon: -120 }),
    cg(4, 5, null, { lat: null, lon: null }),
  ];
  const groups = groupByPoint(list);
  assert.deepEqual(groups.map((g) => g.items.map((c) => c.id)), [["1", "2"], ["3"]]);
  assert.deepEqual(bounds(groups.map((g) => [g.lat, g.lon]), [36, -119]), [[36, -120], [38, -119]]);
  assert.equal(bounds([]), null);
});

test("sortRows: tie-breakers in order, each with its own direction, empties last", async () => {
  const { sortRows } = await import("../js/logic.js");
  const rows = [
    { site: "010", d: 40, fit: 40, max: 30 }, { site: "002", d: 40, fit: 45, max: 30 },
    { site: "003", d: 40, fit: 45, max: 35 }, { site: "001", d: 40, fit: 45, max: 35 },
    { site: "004", d: null, fit: 50, max: 50 }, { site: "005", d: 50, fit: 20, max: 20 },
  ];
  const then = [["d", "desc"], ["fit", "desc"], ["max", "desc"], ["site", "asc"]];
  assert.deepEqual(sortRows(rows, "d", "desc", then).map((r) => r.site), ["005", "001", "003", "002", "010", "004"]);
  // another column picked: the default order still breaks its ties
  assert.deepEqual(sortRows(rows, "max", "asc", then).map((r) => r.site), ["005", "002", "010", "001", "003", "004"]);
});

test("sortRows: numbers, natural text, empties last in both directions, stable", async () => {
  const { sortRows } = await import("../js/logic.js");
  const rows = [{ s: "A10", n: 40 }, { s: "A2", n: null }, { s: "a1", n: 25 }, { s: "", n: 40 }];
  assert.deepEqual(sortRows(rows, "n").map((r) => r.n), [25, 40, 40, null]);
  assert.deepEqual(sortRows(rows, "n", "desc").map((r) => r.n), [40, 40, 25, null]);
  assert.deepEqual(sortRows(rows, "n", "desc").map((r) => r.s), ["A10", "", "a1", "A2"]);  // ties keep order
  assert.deepEqual(sortRows(rows, "s").map((r) => r.s), ["a1", "A2", "A10", ""]);
  assert.deepEqual(sortRows(rows, "s", "desc").map((r) => r.s), ["A10", "A2", "a1", ""]);
});

test("parseFilter: numeric operators, ranges, text contains / not / exact", async () => {
  const { parseFilter } = await import("../js/logic.js");
  const keep = (f, values) => values.filter(parseFilter(f));
  const nums = [20, 30, 35, 40, null];
  assert.deepEqual(keep(">=30", nums), [30, 35, 40]);
  assert.deepEqual(keep(">30", nums), [35, 40]);
  assert.deepEqual(keep("<= 30", nums), [20, 30]);
  assert.deepEqual(keep("<30", nums), [20]);
  assert.deepEqual(keep("30-35", nums), [30, 35]);
  assert.deepEqual(keep("35 - 30", nums), [30, 35]);
  assert.deepEqual(keep("35", nums), [35]);
  assert.deepEqual(keep("", nums), nums);
  const words = ["Back-In", "Pull-Through", "Paved", "Gravel", null, "20/30/50"];
  assert.deepEqual(keep("pull", words), ["Pull-Through"]);
  assert.deepEqual(keep("!gravel", words), ["Back-In", "Pull-Through", "Paved", null, "20/30/50"]);
  assert.deepEqual(keep("=paved", words), ["Paved"]);
  // a number typed into a text column (e.g. amps "20/30/50") falls back to "contains"
  assert.deepEqual(keep("50", words), ["20/30/50"]);
  assert.deepEqual(keep(">=30", ["20/30/50", "Paved"]), [], "comparisons only apply to numbers");
});

test("filterRows combines column filters with AND", async () => {
  const { filterRows } = await import("../js/logic.js");
  const rows = [{ fit: 40, entry: "Pull-Through" }, { fit: 45, entry: "Back-In" }, { fit: 20, entry: "Pull-Through" }];
  assert.deepEqual(filterRows(rows, { fit: ">=30", entry: "pull" }), [rows[0]]);
  assert.deepEqual(filterRows(rows, { fit: "", entry: "  " }), rows);
  assert.deepEqual(filterRows(rows, {}), rows);
});

test("arrange by state puts campgrounds without a state last (like the CLI)", () => {
  const list = [cg(1, 5, null, { state: "", name: "Nowhere" }), cg(2, 5, null, { state: "OR", name: "B" }),
    cg(3, 5, null, { state: "CA", name: "Z" }), cg(4, 5, null, { state: "CA", name: "A" })];
  assert.deepEqual(arrange(list, { sort: "state" }).map((x) => x.id), ["4", "3", "2", "1"]);
});

test("matchesSearch is permissive: case, accents, punctuation, spacing, word order, partial words", async () => {
  const { matchesSearch, searchKey } = await import("../js/logic.js");
  const name = "D.L. Bliss SP - Lower Pine (sites 1-32)";
  for (const q of ["bliss", "BLISS", "dl bliss", "d.l.", "bliss lower", "lower bliss", "low pin", "lowerpine",
    "  pine  ", "sites 1-32", "132", "", "   "]) {
    assert.ok(matchesSearch(name, q), q);
  }
  for (const q of ["bliss upper", "oroville", "pines lake"]) assert.ok(!matchesSearch(name, q), q);
  assert.ok(matchesSearch("GIANT GAP", "giantgap"));
  assert.ok(matchesSearch("Año Nuevo SP", "ano nuevo"));
  assert.ok(matchesSearch("Hook-Up Campsite", "hook up"));
  assert.ok(matchesSearch("Fish & Game", "fish and game"));
  assert.ok(matchesSearch("Big Basin Redwoods  SP Tent Cabins", "redwoods tent"));
  assert.equal(searchKey("  Año—Nuevo!! "), "ano nuevo");
});

test("rvAllowed: exported verdict wins, otherwise the type decides", async () => {
  const { rvAllowed } = await import("../js/logic.js");
  assert.equal(rvAllowed({ type: "STANDARD NONELECTRIC", rv: "No" }), "No");
  assert.equal(rvAllowed({ type: "TENT ONLY NONELECTRIC" }), "No");
  assert.equal(rvAllowed({ type: "Tent Only - Walk-In", rv: null }), "No");
  assert.equal(rvAllowed({ type: "STANDARD NONELECTRIC" }), "Yes");
  assert.equal(rvAllowed({ type: "Hook Up (E/W/S) Campsite" }), "Yes");
  assert.equal(rvAllowed({ type: "Primitive Campsite" }), "");
  assert.equal(rvAllowed({}), "");
});

test("photoUrl only builds links on allowed photo hosts", async () => {
  const { photoUrl } = await import("../js/logic.js");
  const base = "https://cdn.recreation.gov/";
  const path = "public/2018/09/01/21/06/68609_0e6b3701-0aaa-4a2c-be3d-c665f345ea41_700.webp";
  assert.equal(photoUrl(base, path), base + path);
  assert.equal(photoUrl(base, "public/x/y.JPG"), `${base}public/x/y.JPG`);
  assert.equal(photoUrl("https://evil.example/", path), null);
  assert.equal(photoUrl(base, "../../etc/passwd.png"), null);
  assert.equal(photoUrl(base, "/abs.webp"), null);
  assert.equal(photoUrl(base, "public/a.svg"), null);
  assert.equal(photoUrl(base, "public/a b.webp"), null);
  assert.equal(photoUrl(base, null), null);
  assert.equal(photoUrl(null, path), null);
  const ca = "https://www.reservecalifornia.com/images/";
  assert.equal(photoUrl(ca, "California/ParkImages/Units/46876.jpg"), `${ca}California/ParkImages/Units/46876.jpg`);
});

test("every photo host is allowed by the CSP's img-src (vercel.json)", async () => {
  const { PHOTO_HOSTS } = await import("../js/logic.js");
  const vercel = readFileSync(new URL("../../vercel.json", import.meta.url), "utf8");
  const imgSrc = vercel.match(/img-src ([^;]+);/)[1].split(" ");
  for (const host of PHOTO_HOSTS) assert.ok(imgSrc.includes(new URL(host).origin), host);
});

test("directionsUrl builds a Google Maps driving link from what the visitor typed", async () => {
  const { directionsUrl } = await import("../js/logic.js");
  const u = new URL(directionsUrl("123 Main St, Auburn, CA", [39.53431, -121.46701]));
  assert.equal(u.origin + u.pathname, "https://www.google.com/maps/dir/");
  assert.equal(u.searchParams.get("api"), "1");
  assert.equal(u.searchParams.get("origin"), "123 Main St, Auburn, CA");
  assert.equal(u.searchParams.get("destination"), "39.53431,-121.46701");
  assert.equal(u.searchParams.get("travelmode"), "driving");
  assert.equal(new URL(directionsUrl(" 95713 ", [37, -119])).searchParams.get("origin"), "95713");
  assert.equal(directionsUrl("", [37, -119]), null);
  assert.equal(directionsUrl("95713", null), null);
  assert.equal(directionsUrl("95713", [null, null]), null);
});

test("decodeCatalog reads RV counts, and data from before them still loads", () => {
  const columns = ["id", "name", "state", "lat", "lon", "sites", "lengths"];
  const old = decodeCatalog("us", { columns, rows: [[1, "A", "CA", 37, -119, 5, [[30, 5]]]] })[0];
  assert.equal(old.rvSites, null);
  assert.equal(old.rvLengths, null);
  const now = decodeCatalog("us", { columns: [...columns, "rvSites", "rvLengths"],
    rows: [[1, "A", "CA", 37, -119, 5, [[30, 5]], 2, [[30, 2]]], [2, "B", "CA", 37, -119, 3, null, null, null]] });
  assert.equal(now[0].rvSites, 2);
  assert.deepEqual(now[0].rvLengths, [[30, 2]]);
  assert.equal(now[1].rvSites, null);
});

test("rvCatalog: RV-only counts, drops campgrounds without RV sites, keeps unknown ones", () => {
  const catalog = [
    cg(1, 10, [[40, 4], [20, 6]], { rvSites: 4, rvLengths: [[40, 4]] }),
    cg(2, 8, [[15, 8]], { rvSites: 0, rvLengths: [] }),           // tent-only campground
    cg(3, 5, [[30, 5]], { rvSites: null, rvLengths: null }),      // no site details: keep totals
    cg(4, 6, [], { rvSites: 6, rvLengths: [] }),                  // RV sites without lengths
  ];
  const rv = rvCatalog(catalog);
  assert.deepEqual(rv.map((c) => c.id), ["1", "3", "4"]);
  assert.deepEqual([rv[0].sites, rv[0].lengths], [4, [[40, 4]]]);
  assert.deepEqual([rv[1].sites, rv[1].lengths], [5, [[30, 5]]]);
  assert.deepEqual(select(rv, { minSites: 5 }).map((c) => c.id), ["3", "4"]);
  assert.deepEqual(select(rv, { minLength: 30 }).map((c) => c.id), ["1", "3"]);
  assert.equal(catalog[0].sites, 10, "the full catalog is left as it was");
});

test("lengthBand: fixed buckets from '19 and under' to '50+'; no length is 'unknown'", async () => {
  const { lengthBand, LENGTH_BANDS, UNKNOWN_BAND } = await import("../js/logic.js");
  const label = (ft) => lengthBand(ft).label;
  assert.deepEqual([106, 50, 49, 45, 44, 40, 39, 35, 34, 30, 29, 25, 24, 20, 19, 1].map(label), [
    "50+ ft", "50+ ft", "45–49", "45–49", "40–44", "40–44", "35–39", "35–39", "30–34", "30–34", "25–29", "25–29",
    "20–24", "20–24", "19 and under", "19 and under"]);
  assert.equal(LENGTH_BANDS.length, 8);
  for (const v of [null, undefined, 0, "40", Number.NaN]) assert.equal(lengthBand(v), UNKNOWN_BAND, String(v));
});

test("no inline style attributes: the CSP (style-src 'self') would drop them on the deployed site", () => {
  const dir = new URL("../", import.meta.url);
  for (const f of ["index.html", "js/app.js", "js/map.js", "js/logic.js", "js/geocode.js"]) {
    const text = readFileSync(new URL(f, dir), "utf8");
    assert.doesNotMatch(text, /\sstyle\s*=\s*["'`$]/, f);
  }
});

test("every length band has its colour class in styles.css", async () => {
  const { LENGTH_BANDS, UNKNOWN_BAND } = await import("../js/logic.js");
  const css = readFileSync(new URL("../styles.css", import.meta.url), "utf8");
  for (const b of [...LENGTH_BANDS, UNKNOWN_BAND]) assert.match(css, new RegExp(`\\.${b.cls} \\{ background: #`), b.cls);
});

test("saved campground lists: round trip, validation, file names", async () => {
  const { makeList, parseList, listFileName, LIST_FORMAT } = await import("../js/logic.js");
  const doc = makeList("  Tahoe trip ", "?near=95713&maxMiles=300",
    [{ ref: "us:232769", name: "FALLEN LEAF CAMPGROUND", state: "CA" }, { ref: "ca:797", name: "Bidwell Canyon", state: "CA" }],
    new Date("2026-12-02T00:00:00Z"));
  assert.equal(doc.format, LIST_FORMAT);
  assert.equal(doc.name, "Tahoe trip");
  const back = parseList(JSON.stringify(doc));
  assert.deepEqual(back.refs, ["us:232769", "ca:797"]);
  assert.equal(back.criteria, "near=95713&maxMiles=300");  // leading ? dropped
  assert.equal(back.name, "Tahoe trip");
  // bad refs are dropped; duplicates once; nothing valid -> error
  assert.deepEqual(parseList({ ...doc, campgrounds: [{ ref: "us:1" }, { ref: "us:1" }, { ref: "javascript:x" }, {}] }).refs, ["us:1"]);
  assert.throws(() => parseList({ ...doc, campgrounds: [{ ref: "zz:1" }] }), /no campgrounds/);
  assert.throws(() => parseList("{not json"), /isn't JSON/);
  assert.throws(() => parseList({ format: "other" }), /not a saved campground list/);
  assert.throws(() => parseList({ ...doc, version: 2 }), /newer version/);
  assert.equal(parseList({ ...doc, criteria: 5 }).criteria, "");
  assert.equal(listFileName("Tahoe trip!"), "Tahoe-trip.campgrounds.json");
  assert.equal(listFileName("../../etc"), "etc.campgrounds.json");
  assert.equal(listFileName(""), "campgrounds.campgrounds.json");
});
