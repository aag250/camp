#!/bin/sh
# Vercel build: the site from web/ plus the data branch under /data. Fails (keeping the previous deployment
# live) if the data can't be fetched. Downloads one tarball from GitHub; never contacts the booking sites.
set -eu
REPO="${VERCEL_GIT_REPO_OWNER:-aag250}/${VERCEL_GIT_REPO_SLUG:-camp}"
OUT=dist
rm -rf "$OUT"
mkdir -p "$OUT/data"
cp web/index.html web/styles.css "$OUT/"
cp -R web/js "$OUT/js"
cp -R web/vendor "$OUT/vendor"
curl -fsSL --retry 3 "https://codeload.github.com/$REPO/tar.gz/refs/heads/data" | tar -xz --strip-components=1 -C "$OUT/data"
rm -f "$OUT/data/vercel.json"
test -f "$OUT/data/meta.json" || { echo "data branch has no meta.json" >&2; exit 1; }
echo "built $OUT: $(find "$OUT" -type f | wc -l) files, data from $REPO@data"
