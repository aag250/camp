feat-1. [RESOLVED DIFFERENTLY Dec 2026] Driving distance instead of point-to-point distance. Instead of computing road distances in the web app, step 2 has a "Directions" column (when Near is given) linking to Google Maps driving directions from the visitor's Near text to each campground; distances stay straight-line. Options assessed and declined: browser calls to OpenStreetMap's routing server (routing.openstreetmap.de: works, CORS open, but 1 request/s and best-effort), precomputing ZIP -> campground road distances with a self-hosted OSRM (ZIP-only, heavy compute), and Google/Mapbox APIs (key in the page, billing). The CLI keeps `campgrounds --drive`.

feat-2. Implement log-in credentials

feat-3. [ABANDONED Dec 2026: not worth the effort] Other state reservation systems in Nevada, Oregon, Idaho. Assessed, not implemented. Federal campgrounds in these states are already covered via recreation.gov (NV 33, OR 460, ID 289); only state parks were missing. Findings, in case it's revisited (raw captures in research/feat3/, gitignored):
  - Nevada (reservenevada.com): US eDirect / UseDirect, same API as ReserveCalifornia at https://nevadardr.usedirect.com/NevadaRDR/rdr/ (27 parks, 85 facilities; grid has VehicleLength). Feasible and small: generalize the ReserveCalifornia provider to take a base URL, add an "nv:" provider (~85 requests per publish).
  - Idaho (getoutside.idaho.gov, "IDAHO TIME" by Brandt, since Jan 2025): protected by DataDome bot detection. Not feasible without an official feed or permission; don't work around it.
  - Oregon (oregonstateparks.reserveamerica.com, ReserveAmerica/Aspira): server-rendered pages, no public API, terms forbid automated access, and Oregon is replacing the vendor (contract ended 2025, new system budgeted $13.35M/5 yr). Revisit only if the new system is UseDirect.

feat-4. [DONE Dec 2026; live since the ReserveCalifornia republish of Dec 2] Site photos on hover, for recreation.gov and ReserveCalifornia. ReserveCalifornia's images are at https://www.reservecalifornia.com/images/ (the API's own cali-content.usedirect.com host answers 404); a site's photo is California/ParkImages/Units/<UnitId>.jpg (403 when a site has none; the popup then says so). Hotlinking works (no referer check, Dec 2026).

feat-7. [DONE Dec 2026; live since the ReserveCalifornia republish of Dec 2] Site map for ReserveCalifornia campgrounds: the campground's own map picture (Facility.FacilityImage under the same image host) drawn with Leaflet's CRS.Simple, each site at its MapInfo.ImageCoordinateX/Y (its centre in image pixels; -50/-50 = not on the map; "NoMapImage.jpg" = no map), coloured by Max Vehicle Length (no driveway length there). From the grid responses the publish already fetches: no extra requests.

feat-8. [PARTLY DONE Dec 2026] Fill missing site positions (19,406 of 122,573 bookable recreation.gov sites, 15.8%, have none). Done: hand-placed fallback file + tools/place_sites.py, and the neighbour-midpoint estimate (687 sites, 255 campgrounds, 87 fully mapped; see README "Site positions"). Remaining work is hand placement; best yield first: campgrounds with a map image and 3+ positioned sites (84 campgrounds, ~595 missing sites; California RV sites in partly-mapped campgrounds: ~915). Assessed and not pursued:
  - OCR + georeferencing from campground map images: only ~176 gap campgrounds have a map-titled image in the RIDB export (84 of them with 3+ anchors); images are ~700 px, mostly schematic / hand-drawn, not to scale, some reuse numbers per loop. Tesseract read 0-14 labels per map in a 5-map trial; on the one map with enough anchors (Brushy Creek, 11) a local affine fit was median 21 m / 90th pct 81 m off vs 70 m site spacing.
  - OpenStreetMap tourism=camp_pitch with ref: matched 2.5% of missing sites in a 60-campground sample.
  - 1,007 campgrounds (13,803 missing sites) have no positioned site at all: no anchors; only manual georeferencing against roads would help.

bug-10. [DONE Dec 2026: subgrid rows (label / control / note) line the step 1 inputs up] When open on a large screen so that all of the section 1 boxes are in a single horizontal row, the "Near" box is lower than all of the others because the label above it wraps and pushes it down. This is not aestetically pleasing. Make sure they are all aligned. 

bug-11. [DONE Dec 2026: the funnel heads a narrow last column of each site table; Clear sits under it] It's weird that in section 3, the filter icon is on the other side of the map (above it) from the columns that we are actually filtering. If possible, move it to the title row of the table, all the way to the right. 

bug-12. [DONE Dec 2026: a row click (or dot / badge click) picks the site: row highlighted, dot ringed and panned into view; click again to unpick] When the user clicks on a row of the section three table, it should hilight that row and indicate it's corresponding dot on the map

feat-9. [DONE Dec 2026: Settings (top right): Automatic / Side by side / Stacked; automatic = side by side at 1000px+ landscape; remembered per browser] We need a settings menu so that we can deal with horizontally-biased or vertically-biased screens. For mobile, the current orientation makes sense. For large desktop screens, I want the map and associated table (for both section 2 and section 3) to be side by side. Side by side should be the default for desktop browsers, and current layout the default for mobile. This should be togglable in the settings menu. 

bug-13. [DONE Dec 2026: tooltips are shifted back inside the screen (--tip-shift, app.js fitTip)] The tooltips (or at least the very first "righ length" one is displaying slightly off the screen on mobile (the leftmost couple of pixels are cut off

feat-10. [PLANNED Dec 2026, not started] Real-time availability for a date range, admin only. Step 1 gets arrive /
depart dates; step 3 shows which sites are free for those nights. Needs feat-2 (log-in).
  - Why admin only: the standing rule is that visitors never trigger requests to the booking sites. Availability
    can't come from a published snapshot without a large scheduled sweep, so it's fetched on demand, and only for a
    logged-in "Admin" user. Visitors who aren't logged in see the site exactly as now, with no availability controls.
  - Login: a Vercel serverless function checks username / password (password stored only as a hash in Vercel
    environment variables), issues a signed session cookie (HttpOnly, Secure, SameSite=Strict) and rate-limits
    login attempts. Availability requests go through a function that checks the session, enforces the budget and
    pacing below, and caches results. Results are never published to the public data branch.
  - Scope: check only the campgrounds picked in step 2 (typically 10-20), not every campground matching the search.
    Optionally a step 2 "check all shown" with a hard server-side cap (e.g. 100 campgrounds).
  - Query load, measured on the live catalogs for 95713, 300 mi, 30 ft rig, 2+ RV sites: 419 campgrounds match
    (315 recreation.gov, 104 ReserveCalifornia). recreation.gov costs one request per campground per calendar
    month the stay touches; ReserveCalifornia one grid request per campground per stay. So all 419 = 420-735
    requests per search (7-12 min at 1 s, 70-120 min at 10 s); 20 picked campgrounds = 20-40 requests.
  - Pacing: recreation.gov's robots.txt disallows /api and /api/* for all user agents, with Crawl-delay: 10
    (checked Dec 2026). The availability endpoint (/api/camps/availability/campground/<id>/month) is under /api.
    No explicit terms-of-use ban found (FAQ: bot defenses target "large-scale bot attacks"; RIDB is the endorsed
    programmatic route, but has no availability). Plan: read only, never book or hold; 10 s between requests;
    cache each campground-month result ~30 min; a server-side per-hour request budget; back off on 429 / 5xx.
    Our own pacing (cli.py MIN_REMOTE_DELAY 1 s, default --delay 2 s) is self-imposed, not a published limit.
  - Open risk, test first: ReserveCalifornia returns 403 to GitHub Actions runners (datacenter IPs), and Vercel
    functions also run in datacenters. One test request from a deployed function decides it. If blocked,
    recreation.gov still works through Vercel, but ReserveCalifornia needs a relay on a home connection (e.g. a
    small service on this machine), available only while that machine is on.
  - Existing pieces: availability.py (Stay, standardized per-night statuses), RecGov.availability() and
    ReserveCal.campsites(stay=...) already fetch per-night status; the mock server simulates both, with real
    captures in research/avail/.
  - Steps: (1) probe ReserveCalifornia from a Vercel function; (2) login function and session (feat-2);
    (3) availability function with budget, pacing and cache; (4) UI: date range in step 1, per-site free / taken
    for the stay in step 3 with an "as of" time and a link to confirm on the booking page; (5) tests on the mock.
    About a week, plus the home relay if ReserveCalifornia is blocked.
  - Rejected: a nightly published snapshot of all campgrounds (~30,000 recreation.gov requests per sweep, more than
    a GitHub Actions job allows, ReserveCalifornia blocked from Actions, and data hours stale); querying from the
    visitor's browser (cross-site restrictions on the booking APIs, and it would let any visitor trigger requests).

feat-11. [PLANNED Dec 2026, not started] Show each campground's booking window ("books up to 6 months ahead,
through May 29"). Windows are set per campground, not per site.
  - ReserveCalifornia (free, exact): every grid response the publish already makes (one per campground) carries
    Facility.Restrictions {FutureBookingStarts, FutureBookingEnds, MinimumStay, MaximumStay} (also MaxDate). State
    parks are ~6 months (Dec 1 -> May 29 2027 = 179 days); Nevada's UseDirect grid showed ~11 months. Keep
    FutureBookingEnds (and min / max stay) per campground in the CA catalog; show it in step 2 and on step 3's
    headings. Zero extra requests; fills in on the next CA refresh.
  - recreation.gov (no clean source): the RIDB export has no booking-window field. Facility descriptions mention
    window-like phrases in 760 of 5,002 reservable campgrounds, but most are cancellation deadlines ("14 days
    prior") or minimum notice ("at least 7 days in advance"); only ~100-200 state a real window. Too unreliable to
    present. The internal API's campground details (research/cg_232805.json, Mono Hot Springs) have facility_rules
    (maxStay, maxConsecutiveStay, reservationCutOff, maxChanges) but no window field. The internal availability
    API marks unreleased nights "NYR", so the window edge can be inferred, but that's under /api (robots.txt
    disallows it; see feat-10). Windows vary: mostly rolling 6 months, some 12, some fixed release dates (e.g. 5
    months ahead on the 15th), so don't show a "typical" guess.
  - Plan: do ReserveCalifornia when next touching the CA export. For recreation.gov, take it from feat-10: when the
    admin availability check fetches a campground's months, record the NYR boundary and show it; otherwise show
    nothing.

bug-14. [QUEUED Dec 2026] Manzanita Lake Group Campground (recreation.gov 233372) shows no site map. Cause: its 5
group sites ("B20,22", "B24,25,27", "B28,30", "B31,32", "B33,34") have no position in recreation.gov's data
(0,0), and step 3 draws a map only when at least one site has one. Fix idea: each group site is a set of
MANZANITA LAKE (234039) B-loop sites, which do have positions (B20 40.527665,-121.565007 ... B34). Place a
group site at the centroid of its member sites' positions (pos "est", or a new "derived"), matching names
across the two campgrounds (same parent area, names listed in the group site's name). Check how many other
group campgrounds follow this "<site>,<site>" pattern before building it generically.
