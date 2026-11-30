# campinfo

Pull per-campsite attributes (driveway length, max vehicle length, pull-through vs back-in, hookups, …)
from recreation.gov for a list of campgrounds, and write them to CSV. Python 3.10+, standard library only.

## Quick start

```sh
# 1. pick campgrounds: copy lines from templates/campgrounds.txt and remove the leading "# "
# 2. pick attributes: examples/trailer_attributes.txt, or uncomment lines in templates/attributes.txt
python3 -m campinfo fetch examples/campgrounds.txt examples/trailer_attributes.txt --source json --delay 3
```

Output goes to `output/`: one `<id>_<name>.csv` per campground plus `all_campsites.csv`. Columns are
`campground_id, campground, site, loop, type, <your attributes…>, campsite_id, url`.

### Options (`fetch`)

| option | meaning |
|---|---|
| `--source json` | recreation.gov's own web JSON API (`/api/search/campsites`). No key. Undocumented, so it could change. Default. |
| `--source ridb` | Official RIDB API. Needs a key: `--api-key`, `$RIDB_API_KEY`, or a `.ridb_api_key` file in the repo root (gitignored). |
| `--local` | Use the built-in mock server (real captured responses in `tests/fixtures/`) instead of the real sites. |
| `--delay N` | Seconds between requests to the real sites. Default 2, minimum 1. Ignored with `--local`. |
| `--out DIR` | Output directory (default `output/`). |
| `--include-management` | Keep `MANAGEMENT` (camp host / staff) sites. RIDB lists them; the JSON API doesn't. |

Each campground costs 1 request on `json` and 2 on `ridb` (more for campgrounds with over 200 sites).
Requests that get 429 or 5xx back off and retry (honouring `Retry-After`).

### Input files

One entry per line. `#` starts a comment, whole-line or trailing. Attribute names are case-insensitive.
`Equipment: <name>` (e.g. `Equipment: Trailer`) is the site's *permitted equipment* max length rather than
an attribute. It is often the same as `Max Vehicle Length`, but not always.

## Templates

`templates/attributes.txt` lists every attribute name (337), trailer-relevant ones first.
`templates/campgrounds.txt` lists every campground (5,841) with state and site count. Everything is commented out.

Both come from RIDB's daily bulk export (no key needed, ~250 MB download). To regenerate:

```sh
python3 -m campinfo templates                 # downloads the export
python3 -m campinfo templates --zip export.zip  # or use one you already have
```

## Testing

```sh
python3 -m unittest discover -s tests -t .
```

All tests run against the local mock. `tests/__init__.py` blocks any non-localhost connection, so a test
can't accidentally hit the real servers. To try the mock interactively: `python3 -m campinfo.mock_server 8765`.

### Mock behaviour (observed on the real APIs, Nov 2026)

- JSON API: `?fq=asset_id:<id>&size=N&start=M`. Large `size` works. Unknown id gives 200 with `total: 0`.
- RIDB: `apikey` header, 401 `{"error":"Unauthorized Access"}` without one. `limit` above 50 works despite
  the docs. Unknown facility gives 200 with empty `RECDATA` and a blank `FacilityName`.
- RIDB includes `MANAGEMENT` sites; otherwise both sources agree (same 295 sites and driveway lengths
  across the three fixture campgrounds).

### Refreshing fixtures

Fixtures are built by `tools/build_fixtures.py` from raw captures in `research/` (gitignored); its
docstring lists the URLs. Capture politely, then run `python3 tools/build_fixtures.py [IDS…]`.
