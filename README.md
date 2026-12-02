# campinfo

Pull per-campsite attributes (driveway length, max vehicle length, pull-through vs back-in, hookups, …)
for a list of campgrounds, and write them to CSV. Python 3.10+, standard library only.

| prefix | provider | covers |
|---|---|---|
| `us:` | recreation.gov | federal campgrounds (Forest Service, NPS, BLM, Army Corps, …) |
| `ca:` | ReserveCalifornia | California State Parks |

## Quick start

```sh
# 1. pick campgrounds: copy lines from templates/campgrounds.txt (or a `campgrounds` list) and remove the leading "# "
# 2. pick attributes: examples/trailer_attributes.txt, or uncomment lines in templates/attributes.txt
python3 -m campinfo fetch examples/campgrounds_mixed.txt examples/trailer_attributes.txt --delay 3
```

Output goes to `output/`: one `<provider>_<id>_<name>.csv` per campground plus `all_campsites.csv`. Columns are
`provider, campground_id, campground, site, loop, type, <your attributes…>, campsite_id, url`.

### Options (`fetch`)

| option | meaning |
|---|---|
| `--source json` | recreation.gov backend: its own web JSON API. No key. Undocumented, so it could change. Default. |
| `--source ridb` | recreation.gov backend: official RIDB API. Needs a key: `--api-key`, `$RIDB_API_KEY`, or a `.ridb_api_key` file in the repo root (gitignored). |
| `--local` | Use the built-in mock server (real captured responses in `tests/fixtures/`) instead of the real sites. |
| `--delay N` | Seconds between requests to the real sites. Default 2, minimum 1. Ignored with `--local`. |
| `--out DIR` | Output directory (default `output/`). |
| `--raw` | Keep each site's original value spellings instead of the standardized ones. |
| `--include-management` | Keep sites the public can't book (camp host / staff / admin). |
| `--arrive D --depart D` | Check availability for a stay (dates as `2027-06-12`; depart = the morning you leave). |
| `--available-only` | With a stay: keep only sites free every night. |
| `--ignore-cooldown` | Skip the growing wait between back-to-back real runs (see below). |

Requests that get 429 or 5xx back off and retry (honouring `Retry-After`). Request cost per campground:

| provider | cost |
|---|---|
| `us` (json) | 1 (more over 200 sites) |
| `us` (ridb) | 2 |
| `ca` | 1 if you only ask for `Max Vehicle Length`; otherwise 1 + one per site (e.g. 32 for a 31-site campground). Plus 3 once per run. |

### Availability

```sh
python3 -m campinfo fetch my_list.txt examples/trailer_attributes.txt --arrive 2027-06-12 --depart 2027-06-15
python3 -m campinfo fetch my_list.txt examples/trailer_attributes.txt --arrive 2027-06-12 --depart 2027-06-15 --available-only
```

Adds three columns: `available` (`Yes` = free every night, `Partial`, `No`), `nights_free` (`2/3`), and
`nights` (`06-12 Available; 06-13 Reserved; 06-14 Available`). Night statuses are the same for every provider:

| status | meaning |
|---|---|
| Available | can be reserved |
| Reserved | already booked |
| Walk-in | first-come, first-served that night |
| Not Reservable | first-come site (recreation.gov) |
| Not Yet Released | beyond the booking window (about 6 months ahead on both sites) |
| Closed | closed that night |
| Unavailable | blocked, out of season, or no data for that night |

Cost: recreation.gov adds 1 request per campground per calendar month the stay touches (always via its web
API, even with `--source ridb`, which has no availability). ReserveCalifornia adds nothing: the site list
request carries the nights. It's a snapshot; popular sites go within minutes of release. Not a cancellation
watcher: don't loop it.

### Cooldown

Real (non-`--local`) `fetch` runs are logged in `.cache/cooldown.json`. Back-to-back runs must be spaced out
by a gap that doubles each time: 30 s before the 2nd, then 1, 2, 4, 8, 16 min, then 30 min (cap). An hour
without runs resets it. A run that comes too soon is refused before sending anything, with the time left.
`--ignore-cooldown` overrides it. This is on top of the per-request `--delay` and the automatic back-off when
a site answers 429 / 5xx.

### Input files

One entry per line. `#` starts a comment, whole-line or trailing.

- **Campgrounds:** `us:232805`, `ca:797`. A bare number means `us:`. One list can mix providers.
- **Attributes:** case-insensitive. Shared names (e.g. `Max Vehicle Length`, `Driveway Entry`, `Site Length`)
  work for every provider that has the data; a provider's own field names work too (e.g. `Hook Up Type` on `ca`).
  `Equipment: <name>` (e.g. `Equipment: Trailer`) is recreation.gov's *permitted equipment* max length.
  An attribute a provider doesn't report is left blank, never guessed: ReserveCalifornia has no `Driveway Length`.

### Standardized values

Values are cleaned up the same way for every provider, so columns sort and filter consistently:

| attribute | examples in the wild | becomes |
|---|---|---|
| lengths (driveway, vehicle, site, …) | `30'`, `55 ft`, `70FT`, `40.0` | `30`, `55`, `70`, `40` |
| Driveway Entry | `Back-in`, `Back In`, `Pull-Thru`, `Unknown` | `Back-In`, `Pull-Through`, `N/A` |
| Electricity / Full Hookup | `50 amps`, `50 /20/30/50`, `None` | `50`, `20/30/50`, `No` |
| yes/no attributes | `Y`, `true`, `YES`, `Sewer Hookup` | `Yes` (and `No`) |
| Surface, Grade, Shade | `GRAVEL`, `Paved ` | `Gravel`, `Paved` |
| Site Access | `Drive In`, `Hike In` | `Drive-In`, `Hike-In` |

Anything else passes through unchanged. `--raw` turns all of this off. Rules live in `campinfo/normalize.py`.

## Templates

| file | contents |
|---|---|
| `templates/campgrounds.txt` | every campground from every provider (5,841 us + 514 ca), by state then name, commented out |
| `templates/attributes.txt` | every attribute name, trailer-relevant first, tagged `[us]`, `[ca]` or `[us ca]` |
| `templates/campgrounds.csv`, `attribute_names.csv` | the data behind them (used by `campgrounds` and partial refreshes) |

```sh
python3 -m campinfo templates                         # refresh all providers (us downloads ~250 MB)
python3 -m campinfo templates --zip export.zip        # us from an already-downloaded RIDB export
python3 -m campinfo templates --providers ca          # refresh one provider, keep the rest
```

ReserveCalifornia's list includes cabins, picnic areas and en-route parking as well as campgrounds: its API
has no facility type to filter on.

`campgrounds.csv` stores, per campground, the number of **bookable** sites and a `lengths` histogram of them
by fit length (`40x31;36x2` = 31 sites fit 40 ft, 2 fit 36 ft; see `--min-length` below). Bookable means recreation.gov's
camp-host / staff sites (type `MANAGEMENT`, or "host" in the site's name or loop, e.g. Fallen Leaf's site 069 in loop `HOST`) and ReserveCalifornia's non-web-bookable units don't count. ReserveCalifornia's list doesn't include counts or
lengths, so they are fetched with `--count-sites` (one request per campground, ~514, about 17 minutes at the polite
2-second pace): `python3 -m campinfo templates --providers ca --count-sites`.

## Filtered and nearby lists

`campgrounds` writes a list from the saved catalog: no downloads, nothing sent anywhere unless you use `--drive`.

```sh
python3 -m campinfo campgrounds --min-sites 2                              # drop 0- and 1-site campgrounds
python3 -m campinfo campgrounds --min-sites 2 --min-length 30              # 2+ sites, 1+ fits 30 ft
python3 -m campinfo campgrounds --min-sites 2 --states CA,OR --providers us
python3 -m campinfo campgrounds --near 93720 --max-miles 150 --min-sites 2  # straight-line distance
python3 -m campinfo campgrounds --near 93720 --max-miles 150 --min-sites 2 --drive   # road miles + time
python3 -m campinfo campgrounds --near 37.08,-119.3 --max-miles 60         # lat,lon works too
```

Output goes to `templates/campgrounds_<filters>.txt` (gitignored; `--out FILE` to choose), in the same
commented-out format as `campgrounds.txt`.

- `--min-sites N`: at least N bookable sites in total.
- `--min-length FEET`: at least one bookable site that fits FEET; each line then shows e.g.
  `(53 sites, 50 fit 30 ft, max 106 ft)`, where max is the longest site. The two are independent: 100 sites with one that fits passes
  `--min-sites 2 --min-length 40`; a campground with a single site doesn't. It's **permissive**: a site fits if *any* of its lengths is long enough.
  - recreation.gov: the largest of Max Vehicle Length, Driveway Length, Site Length, and the permitted
    Trailer / RV / Fifth Wheel lengths.
  - ReserveCalifornia: Max Vehicle Length (the only length in its per-campground listing; Site Length and Pad
    Length are per-site requests).
  - Sites with no length, or 0 (tent / walk-in), don't count as fitting. Permissive means a site can pass on
    a long driveway while being rated for shorter rigs, so check the `fetch` columns before booking.
- Campgrounds whose counts / lengths were never measured are kept, not guessed: ReserveCalifornia needs
  `templates --providers ca --count-sites` first.

**Straight-line** (default) is instant and offline but can be far off in the mountains.

**`--drive`** asks an [OSRM](https://project-osrm.org/) server for road distance and drive time
(OpenStreetMap data, © OpenStreetMap contributors) and sorts by road miles; `--max-miles` is then road miles.

- It needs `--max-miles`: only campgrounds within that many *straight-line* miles are routed (road distance
  is never shorter), at most 2,000 per run. That is ~1 request per 99 locations.
- Default server: the public OSRM demo (`router.project-osrm.org`), which allows light use only. Results are
  cached in `.cache/drive_cache.json`, so repeating a search costs nothing. `--router-url` uses another OSRM
  server, e.g. one you run yourself.
- **Privacy:** your origin point (the ZIP's center, or the lat,lon you give) is sent to the routing server.
- `~42 mi` means the campground's point is over 3 miles from any road, so the figure is approximate. This is
  common for ReserveCalifornia, which has one point per park.
- Campgrounds with no road route are listed in their own section.

Other notes:
- ZIP locations come from the Census ZCTA gazetteer in `campinfo/data/` (rebuild with
  `tools/build_zip_centroids.py`). PO-box-only ZIPs have no location; use `lat,lon` for those.
- Campgrounds with no coordinates are listed at the end; with `--max-miles`, only those in the same states as
  your results.
- ReserveCalifornia coordinates are per park, so every campground in a park gets the same distance.

## Web app

A static site in `web/` (plain HTML/CSS/JS modules, no build step) for Vercel: pick criteria (rig length,
minimum sites, ZIP + radius, states, booking sites, sort), tick campgrounds from the resulting list, and see
their sites with booking links and a CSV download.

**The page never contacts the booking sites.** It only reads its own `/data/` files, enforced by a
`connect-src 'self'` Content-Security-Policy (`vercel.json`). Distances are straight-line only.

The data lives on the **`data` branch**, which holds a single commit (force-pushed, no history). You refresh it
locally; it is the only thing that queries the booking sites for the web app:

```sh
python3 tools/publish_data.py                                  # both providers: ~250 MB download + ~520 requests
python3 tools/publish_data.py --providers us --zip export.zip  # recreation.gov from a downloaded export, 0 requests
python3 tools/publish_data.py --providers ca                   # state parks only (~17 min at 2 s/request)
python3 tools/publish_data.py --local --no-push                # dry run against the mock
```

Under the hood that runs `python3 -m campinfo export-web --out <checkout of data>`:

| file | contents |
|---|---|
| `meta.json` | per provider: when generated, counts, source |
| `<provider>/catalog.json` | every campground: id, name, state, lat/lon, bookable sites, fit-length histogram |
| `<provider>/sites/<STATE>.json` | every bookable site's standardized attributes and booking link (`XX` = no state) |
| `zips/<NN>.json` | ZIP centroids by first two digits |

recreation.gov sites come straight from the bulk export (all ~122k bookable sites, about 25 MB raw, ~1.5 MB
gzipped across 52 state files). ReserveCalifornia sites come from one site-list request per campground, so they
carry max vehicle length but not driveway grade, surface or hookups (those need a request per site; use `fetch`).
GitHub-hosted runners can reach recreation.gov but get **403 from ReserveCalifornia** (checked Dec 2026), which
is why refreshes run locally.

**Site positions (step 3's site map).** About 16% of recreation.gov's bookable sites have no latitude/longitude.
`export-web` fills some of the gaps (`campinfo/sitepos.py`); the `pos` column says which:
- `manual`: placed by hand from the campground's map, kept in `campinfo/data/site_positions.json`. Make them with
  `python3 tools/place_sites.py --zip export.zip` (a local page on 127.0.0.1:8770: pick a campground, click a missing
  site, click its spot; saved at once). Commit the file, then republish the data.
- `est`: a numbered site whose neighbours (13 and 15 for 14) both have positions close together goes halfway
  between them (typically ~19 m off, about one site-width); shown with a "~" and a dotted border.

Official positions are never replaced. `python3 tools/place_sites.py --zip export.zip --report` lists the
campgrounds the fallbacks fill (CSV). Feasibility notes (map images, OCR, OpenStreetMap): see todo.md feat-8.

Preview locally: `python3 -m campinfo export-web --local --out /tmp/webdata && python3 tools/serve_web.py /tmp/webdata`.

### Deployment (Vercel Hobby)

The Vercel project is connected to this repo and builds `master` with the root `vercel.json`: `web/build.sh`
copies `web/` to `dist/` and downloads the `data` branch (one tarball from GitHub) into `dist/data/`. If the data
can't be fetched the build fails and the previous deployment stays live. Pushes to `data` and the probe branches
don't deploy anything.

Publishing data doesn't push to `master`, so to make the site pick it up automatically create a **Deploy Hook**
(Vercel → Project Settings → Git → Deploy Hooks, branch `master`) and save its URL in `.vercel_deploy_hook`
(gitignored; it's a secret). `tools/publish_data.py` calls it after pushing. Without it, redeploy from the
Vercel dashboard.

## Adding a provider

Everything outside `campinfo/providers/` is provider-neutral. A provider is a `Provider` subclass
(`campinfo/providers/__init__.py`) registered in `registry()`, with:

- `campsites(campground_id, wanted)`: all sites as `Campsite` objects, values passed through `normalize`.
- `catalog(log)`: campgrounds (id, name, state, lat, lon, sites) and attribute names for the templates.
- `mock(fixtures, state)`: route handler for the local mock, serving `tests/fixtures/<provider>/`.
- `shared_attributes`: the shared names it fills, for the `[..]` tags in `attributes.txt`.

Then add its prefix to `model.PROVIDER_PREFIXES` and a subclass of `ProviderContract` in
`tests/test_contract.py` to run the checks every provider must pass.

## Testing

```sh
python3 -m unittest discover -s tests -t .
```

All tests run against the local mock. CI (`.github/workflows/ci.yml`) also runs the web app's logic tests
under Node (`node --test 'web/test/*.test.mjs'`), including a parity check against the CLI's own filtering on the same data. `tests/__init__.py` blocks any non-localhost connection, so a test
can't accidentally hit the real servers. To try the mock interactively: `python3 -m campinfo.mock_server 8765`.

### Observed API behaviour (Nov 2026), mirrored by the mock

**recreation.gov**
- JSON API: `?fq=asset_id:<id>&size=N&start=M`. Large `size` works. Unknown id gives 200 with `total: 0`.
- RIDB: `apikey` header, 401 `{"error":"Unauthorized Access"}` without one. `limit` above 50 works despite
  the docs. Unknown facility gives 200 with empty `RECDATA` and a blank `FacilityName`. RIDB includes
  `MANAGEMENT` sites; otherwise both backends agree.

**ReserveCalifornia**
- The API host comes from `https://www.reservecalifornia.com/config.json` (`rdrApiUrl`), read on every run;
  the old host `calirdr.usedirect.com` was retired in 2026 and now resolves to `0.0.0.0`.
- `POST search/grid` lists a campground's sites with `VehicleLength`; everything else needs
  `GET search/details/<unit>/…` per site. Unknown id gives 200 with `"Invalid FacilityId…"` and no units.
- The grid returns sites even for off-season dates; campinfo asks for the next July 15 anyway.
- Sites with `AllowWebBooking: false` are treated like recreation.gov's `MANAGEMENT` sites.

### Refreshing fixtures

Raw captures live in `research/` (gitignored).

- recreation.gov: `tools/build_fixtures.py` (its docstring lists the URLs to capture).
- ReserveCalifornia: `python3 tools/capture_reservecal.py --delay 2 797 453 1119`, then
  `python3 tools/build_fixtures_reservecal.py`.
