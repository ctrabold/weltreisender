# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright", "pillow"]
# ///
"""Save each day's map (Leaflet, OpenStreetMap tiles, route and markers) as an image for the book.

The book PDF (layouts/journey-book.html) shows these images instead of a live map, so building the
PDF makes no map requests. The images are made once from the running site and kept in the repo:

    hugo server                                   # or any served build of the site
    uv run scripts/make-map-images.py             # dry run: lists what would be fetched
    uv run scripts/make-map-images.py --apply     # fetch missing images (existing ones are kept)
    uv run scripts/make-map-images.py --apply --force   # redo all

Output: assets/maps/<year>/<month>/<post>.webp, one per post with a route leg (data/routes).
Considerate towards the OpenStreetMap tile servers (their usage policy discourages bulk
downloads): only missing images are fetched, one page every --delay seconds, with an identifying
user agent. Every image keeps the OSM credit; the book adds it below the map as well.
First run only: `uv run --with playwright playwright install chromium`.
"""

import argparse
import io
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ROUTES = ROOT / "data" / "routes"
OUT = ROOT / "assets" / "maps"
USER_AGENT = "weltreisender-book-maps/1.0 (one-off render for a personal travel diary; github.com/ctrabold/weltreisender)"


def post_url(base: str, route: Path) -> str:
    """data/routes/2009/05/2009-05-21a.json -> <base>2009/05/21a/ (German page, the location source)."""
    year, month = route.parent.parent.name, route.parent.name
    day = route.stem.split("-", 2)[2]
    return f"{base.rstrip('/')}/{year}/{month}/{day}/"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--base",
        default="http://localhost:1313/weltreisender/",
        help="served site (default: hugo server)",
    )
    ap.add_argument(
        "--apply", action="store_true", help="fetch and write images (default: dry run)"
    )
    ap.add_argument("--force", action="store_true", help="redo existing images")
    ap.add_argument(
        "--delay", type=float, default=2.0, help="seconds between pages (default 2)"
    )
    ap.add_argument(
        "--limit", type=int, default=0, help="make at most this many images (0 = all)"
    )
    ap.add_argument(
        "--only",
        action="append",
        default=[],
        help="only this leg, e.g. 2009/06/2009-06-04 (repeatable, redoes it)",
    )
    args = ap.parse_args()

    routes = sorted(ROUTES.glob("*/*/*.json"))
    todo = [
        r
        for r in routes
        if args.force or not (OUT / r.relative_to(ROUTES)).with_suffix(".webp").exists()
    ]
    print(f"{len(routes)} route legs, {len(todo)} map image(s) to make")
    if args.only:
        todo = [
            r for r in routes if str(r.relative_to(ROUTES).with_suffix("")) in args.only
        ]
    if args.limit:
        todo = todo[: args.limit]
    if not args.apply:
        for r in todo[:10]:
            print("  would fetch", post_url(args.base, r))
        return 0

    made = failed = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(
            viewport={"width": 1280, "height": 900},
            device_scale_factor=2,
            user_agent=USER_AGENT,
        )
        for r in todo:
            url = post_url(args.base, r)
            try:
                page.goto(url, wait_until="networkidle", timeout=60000)
                box = page.locator(".leaflet-container").first
                box.wait_for(timeout=15000)
                # all tiles loaded, controls out of the picture (the credit stays)
                page.wait_for_function(
                    "() => [...document.querySelectorAll('.leaflet-tile')].every(t => t.complete)",
                    timeout=30000,
                )
                page.add_style_tag(
                    content=".leaflet-control-zoom, .leaflet-control-minimap-toggle-display { display: none !important; }"
                )
                png = box.screenshot()
                dest = (OUT / r.relative_to(ROUTES)).with_suffix(".webp")
                dest.parent.mkdir(parents=True, exist_ok=True)
                Image.open(io.BytesIO(png)).convert("RGB").save(
                    dest, "WEBP", quality=80
                )
                made += 1
                print("ok  ", dest.relative_to(ROOT))
            except Exception as e:  # noqa: BLE001 - report and continue with the next day
                failed += 1
                print("FAIL", url, str(e).splitlines()[0], file=sys.stderr)
            time.sleep(args.delay)
        browser.close()
    print(f"{made} image(s) written, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
