feat-1. Implement driving distance instead of point-to-point distance

feat-2. Implement log-in credentials

feat-3. [ABANDONED Dec 2026: not worth the effort] Other state reservation systems in Nevada, Oregon, Idaho. Assessed, not implemented. Federal campgrounds in these states are already covered via recreation.gov (NV 33, OR 460, ID 289); only state parks were missing. Findings, in case it's revisited (raw captures in research/feat3/, gitignored):
  - Nevada (reservenevada.com): US eDirect / UseDirect, same API as ReserveCalifornia at https://nevadardr.usedirect.com/NevadaRDR/rdr/ (27 parks, 85 facilities; grid has VehicleLength). Feasible and small: generalize the ReserveCalifornia provider to take a base URL, add an "nv:" provider (~85 requests per publish).
  - Idaho (getoutside.idaho.gov, "IDAHO TIME" by Brandt, since Jan 2025): protected by DataDome bot detection. Not feasible without an official feed or permission; don't work around it.
  - Oregon (oregonstateparks.reserveamerica.com, ReserveAmerica/Aspira): server-rendered pages, no public API, terms forbid automated access, and Oregon is replacing the vendor (contract ended 2025, new system budgeted $13.35M/5 yr). Revisit only if the new system is UseDirect.

feat-4. Site photos on hover: done for recreation.gov. Remaining: ReserveCalifornia. Its site photos are at paths like "ParkImages/Units/<unit id>.jpg", but the image host is unknown (cali-content.usedirect.com/... and www.reservecalifornia.com/... both fail). Find it by opening a state-park site page in a browser and checking the Network tab for the photo URL; then confirm it allows hotlinking and add it to the export (photoBase) and CSP img-src.

feat-6. Close the feat-5 gap: the "hide sites that don't take RVs" filter only applies to step 3. Step 2's campground "Sites" / "Fit" / "Longest" counts still include tent-only, walk-in and similar sites (e.g. Auburn SRA - Mineral Bar, all tent sites, still appears). Store RV-only counts and lengths in the catalog so step 2 can filter on them too (republish: free for recreation.gov, ~514 requests for ReserveCalifornia).
