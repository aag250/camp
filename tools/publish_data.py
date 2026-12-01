"""Refresh the web app's data and force-push it to the `data` branch as a single commit (no history).

Runs locally, by you: this is the only thing that queries the booking sites for the web app.
Providers you don't refresh keep their current files from the remote data branch.

Usage:
  python3 tools/publish_data.py                       # both providers (~250 MB download + ~520 requests)
  python3 tools/publish_data.py --providers us --zip research/ridb_export/export.zip
  python3 tools/publish_data.py --providers ca
  python3 tools/publish_data.py --local --no-push     # dry run against the mock, nothing leaves the machine
  python3 tools/publish_data.py --redeploy-only       # just trigger the Vercel deploy hook
Extra options (--delay, --ignore-cooldown) are passed to `campinfo export-web`.
"""
import argparse
import json
import subprocess
import urllib.error
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANCH = "data"
# Vercel Deploy Hook URL (Project Settings -> Git -> Deploy Hooks, branch master). Secret: gitignored.
HOOK_FILE = ROOT / ".vercel_deploy_hook"


def git(*args, cwd, capture=False):
    result = subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None)
    return result.stdout.strip() if capture else None


def tarball_url(remote):
    """GitHub's download of the data branch, which web/build.sh fetches. None if the remote isn't GitHub."""
    import re
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", remote)
    return f"https://codeload.github.com/{m.group(1)}/{m.group(2)}/tar.gz/refs/heads/{BRANCH}" if m else None


def tarball_etag(url):
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            return r.headers.get("ETag")
    except OSError:
        return None


def wait_for_tarball(url, old_etag, timeout=180):
    """GitHub serves the branch tarball from a cache that lags a push; a deploy started too early builds the
    old data. Wait until the tarball's ETag changes (or give up after `timeout` seconds)."""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        etag = tarball_etag(url)
        if etag and etag != old_etag:
            return True
        time.sleep(10)
    return False


def redeploy():
    """Vercel only rebuilds on pushes to master; a deploy hook makes it pick up the new data."""
    if not HOOK_FILE.exists():
        print(f"no {HOOK_FILE.name}: redeploy the site from the Vercel dashboard to pick up the new data")
        return
    import urllib.request
    url = HOOK_FILE.read_text().strip()
    if not url.startswith("https://api.vercel.com/v1/integrations/deploy/"):
        print(f"{HOOK_FILE.name} doesn't look like a Vercel deploy hook URL; not calling it")
        return
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="POST"), timeout=30) as r:
            job = json.loads(r.read() or b"{}").get("job", {})
            print(f"Vercel redeploy triggered (HTTP {r.status}, job {job.get('id', '?')}); live in about a minute")
    except urllib.error.URLError as e:
        print(f"Vercel deploy hook failed ({e}); the data is pushed, redeploy from the dashboard")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-push", action="store_true", help="build and commit in a temp dir, then stop")
    ap.add_argument("--keep", action="store_true", help="print and keep the temp checkout")
    ap.add_argument("--redeploy-only", action="store_true",
                    help="just trigger the Vercel deploy hook (to test it, or to pick up data pushed earlier)")
    args, export_args = ap.parse_known_args()
    if args.redeploy_only:
        if not HOOK_FILE.exists():
            sys.exit(f"no {HOOK_FILE.name}: create a Deploy Hook in Vercel and save its URL there")
        redeploy()
        return

    remote = git("remote", "get-url", "origin", cwd=ROOT, capture=True)
    tmp = Path(tempfile.mkdtemp(prefix="campinfo-data-"))
    work = tmp / "data"
    git("init", "-q", "-b", BRANCH, str(work), cwd=tmp)
    git("remote", "add", "origin", remote, cwd=work)
    has_branch = subprocess.run(["git", "ls-remote", "--exit-code", "--heads", "origin", BRANCH], cwd=work,
                                stdout=subprocess.DEVNULL).returncode == 0
    if has_branch:
        git("fetch", "-q", "--depth", "1", "origin", BRANCH, cwd=work)
        git("checkout", "-q", "FETCH_HEAD", "--", ".", cwd=work)
        print(f"started from the current {BRANCH} branch")

    cmd = [sys.executable, "-m", "campinfo", "export-web", "--out", str(work), *export_args]
    subprocess.run(cmd, cwd=ROOT, check=True)

    # Vercel deploys every pushed branch; this branch is data, not a site.
    (work / "vercel.json").write_text('{"git": {"deploymentEnabled": false}}\n')
    source = git("rev-parse", "--short", "HEAD", cwd=ROOT, capture=True)
    git("add", "-A", cwd=work)
    git("-c", "user.name=campinfo", "-c", "user.email=campinfo@users.noreply.github.com",
        "commit", "-q", "-m", f"web data (campinfo {source})", cwd=work)
    size = sum(f.stat().st_size for f in work.rglob("*") if f.is_file() and ".git" not in f.parts)
    print(f"data commit ready: {size / 1e6:.1f} MB in {work}")
    if args.no_push:
        print("--no-push: not pushed")
    else:
        url = tarball_url(remote)
        before = tarball_etag(url) if url else None
        git("push", "-q", "-f", "origin", f"{BRANCH}:{BRANCH}", cwd=work)
        print(f"force-pushed {BRANCH} (single commit, previous data replaced)")
        if url and HOOK_FILE.exists():
            print("waiting for GitHub's download of the branch to update before redeploying...")
            if not wait_for_tarball(url, before):
                print("still the old download after 3 minutes; redeploying anyway (rerun --redeploy-only if stale)")
        redeploy()
    if args.keep or args.no_push:
        print(f"checkout kept at {work}")
    else:
        subprocess.run(["rm", "-rf", str(tmp)], check=True)


if __name__ == "__main__":
    main()
