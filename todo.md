feat-1. Implement driving distance instead of point-to-point distance

feat-2. Implement log-in credentials

feat-3. Check if there are other state or local reservation systems similar to ReserveCalifornia, in nevada, oregon, idaho. Report on the feasibility of integrating each one before proceeding with implementation. 

feat-4. Site photos on hover: done for recreation.gov. Remaining: ReserveCalifornia. Its site photos are at paths like "ParkImages/Units/<unit id>.jpg", but the image host is unknown (cali-content.usedirect.com/... and www.reservecalifornia.com/... both fail). Find it by opening a state-park site page in a browser and checking the Network tab for the photo URL; then confirm it allows hotlinking and add it to the export (photoBase) and CSP img-src.

feat-6. Close the feat-5 gap: the "hide sites that don't take RVs" filter only applies to step 3. Step 2's campground "Sites" / "Fit" / "Longest" counts still include tent-only, walk-in and similar sites (e.g. Auburn SRA - Mineral Bar, all tent sites, still appears). Store RV-only counts and lengths in the catalog so step 2 can filter on them too (republish: free for recreation.gov, ~514 requests for ReserveCalifornia).
