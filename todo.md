feat-1. [RESOLVED DIFFERENTLY Dec 2026] Driving distance instead of point-to-point distance. Instead of computing road distances in the web app, step 2 has a "Directions" column (when Near is given) linking to Google Maps driving directions from the visitor's Near text to each campground; distances stay straight-line. Options assessed and declined: browser calls to OpenStreetMap's routing server (routing.openstreetmap.de: works, CORS open, but 1 request/s and best-effort), precomputing ZIP -> campground road distances with a self-hosted OSRM (ZIP-only, heavy compute), and Google/Mapbox APIs (key in the page, billing). The CLI keeps `campgrounds --drive`.

feat-2. Implement log-in credentials

feat-3. [ABANDONED Dec 2026: not worth the effort] Other state reservation systems in Nevada, Oregon, Idaho. Assessed, not implemented. Federal campgrounds in these states are already covered via recreation.gov (NV 33, OR 460, ID 289); only state parks were missing. Findings, in case it's revisited (raw captures in research/feat3/, gitignored):
  - Nevada (reservenevada.com): US eDirect / UseDirect, same API as ReserveCalifornia at https://nevadardr.usedirect.com/NevadaRDR/rdr/ (27 parks, 85 facilities; grid has VehicleLength). Feasible and small: generalize the ReserveCalifornia provider to take a base URL, add an "nv:" provider (~85 requests per publish).
  - Idaho (getoutside.idaho.gov, "IDAHO TIME" by Brandt, since Jan 2025): protected by DataDome bot detection. Not feasible without an official feed or permission; don't work around it.
  - Oregon (oregonstateparks.reserveamerica.com, ReserveAmerica/Aspira): server-rendered pages, no public API, terms forbid automated access, and Oregon is replacing the vendor (contract ended 2025, new system budgeted $13.35M/5 yr). Revisit only if the new system is UseDirect.

feat-4. [DONE Dec 2026; live once the ReserveCalifornia data is republished] Site photos on hover, for recreation.gov and ReserveCalifornia. ReserveCalifornia's images are at https://www.reservecalifornia.com/images/ (the API's own cali-content.usedirect.com host answers 404); a site's photo is California/ParkImages/Units/<UnitId>.jpg (403 when a site has none; the popup then says so). Hotlinking works (no referer check, Dec 2026).

feat-7. [DONE Dec 2026; live once the ReserveCalifornia data is republished] Site map for ReserveCalifornia campgrounds: the campground's own map picture (Facility.FacilityImage under the same image host) drawn with Leaflet's CRS.Simple, each site at its MapInfo.ImageCoordinateX/Y (its centre in image pixels; -50/-50 = not on the map; "NoMapImage.jpg" = no map), coloured by Max Vehicle Length (no driveway length there). From the grid responses the publish already fetches: no extra requests.

feat-8. [PARTLY DONE Dec 2026] Fill missing site positions (19,406 of 122,573 bookable recreation.gov sites, 15.8%, have none). Done: hand-placed fallback file + tools/place_sites.py, and the neighbour-midpoint estimate (687 sites, 255 campgrounds, 87 fully mapped; see README "Site positions"). Remaining work is hand placement; best yield first: campgrounds with a map image and 3+ positioned sites (84 campgrounds, ~595 missing sites; California RV sites in partly-mapped campgrounds: ~915). Assessed and not pursued:
  - OCR + georeferencing from campground map images: only ~176 gap campgrounds have a map-titled image in the RIDB export (84 of them with 3+ anchors); images are ~700 px, mostly schematic / hand-drawn, not to scale, some reuse numbers per loop. Tesseract read 0-14 labels per map in a 5-map trial; on the one map with enough anchors (Brushy Creek, 11) a local affine fit was median 21 m / 90th pct 81 m off vs 70 m site spacing.
  - OpenStreetMap tourism=camp_pitch with ref: matched 2.5% of missing sites in a 60-campground sample.
  - 1,007 campgrounds (13,803 missing sites) have no positioned site at all: no anchors; only manual georeferencing against roads would help.

bug-10. [DONE Dec 2026: subgrid rows (label / control / note) line the step 1 inputs up] When open on a large screen so that all of the section 1 boxes are in a single horizontal row, the "Near" box is lower than all of the others because the label above it wraps and pushes it down. This is not aestetically pleasing. Make sure they are all aligned. 

bug-11. [DONE Dec 2026: the funnel heads a narrow last column of each site table; Clear sits under it] It's weird that in section 3, the filter icon is on the other side of the map (above it) from the columns that we are actually filtering. If possible, move it to the title row of the table, all the way to the right. 

bug-12. [DONE Dec 2026: a row click (or dot / badge click) picks the site: row highlighted, dot ringed and panned into view; click again to unpick] When the user clicks on a row of the section three table, it should hilight that row and indicate it's corresponding dot on the map

feat-9. [DONE Dec 2026: Settings (top right): Automatic / Side by side / Stacked; automatic = side by side at 1000px+ landscape; remembered per browser] We need a settings menu so that we can deal with horizontally-biased or vertically-biased screens. For mobile, the current orientation makes sense. For large desktop screens, I want the map and associated table (for both section 2 and section 3) to be side by side. Side by side should be the default for desktop browsers, and current layout the default for mobile. This should be togglable in the settings menu. 

bug-13. [DONE Dec 2026: tooltips are shifted back inside the screen (--tip-shift, app.js fitTip)] The tooltips (or at least the very first "righ length" one is displaying slightly off the screen on mobile (the leftmost couple of pixels are cut off


