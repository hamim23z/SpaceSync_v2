import argparse
import csv
import re
import time
from pathlib import Path
import pandas as pd
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CSV_IN = ROOT / "datasets" / "catalog.csv"
OUT = ROOT / "datasets" / "item_models"
PROBE = ROOT / "datasets" / "item_models_probe.csv"
DEBUG = ROOT / "datasets" / "probe_debug"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)

def is_model(url: str, content_type: str) -> bool:
    path = url.lower().split("?")[0]
    return path.endswith(".glb") or path.endswith(".gltf") or "gltf" in content_type or content_type.startswith("model/")

def pick(urls):
    for bad in (("photogram", "draco"), ("photogram",), ()):
        for u in urls:
            if not any(b in u.lower() for b in bad):
                return u
    return urls[0] if urls else None

def dismiss_cookies(page):
    for sel in ("#onetrust-reject-all-handler", "#onetrust-accept-btn-handler"):
        try:
            if page.locator(sel).count() and page.locator(sel).first.is_visible():
                page.locator(sel).first.click(timeout=2000)
                return
        except Exception:
            pass
    for name in (r"reject|decline|necessary only", r"accept"):
        try:
            btn = page.get_by_role("button", name=re.compile(name, re.I))
            if btn.count() and btn.first.is_visible():
                btn.first.click(timeout=2000)
                return
        except Exception:
            pass

def click_3d(page) -> bool:
    candidates = (
        page.get_by_role("button", name=re.compile(r"3d", re.I)),
        page.get_by_role("link", name=re.compile(r"3d", re.I)),
        page.locator("[aria-label*='3D' i]"),
        page.locator("[title*='3D' i]"),
    )
    for loc in candidates:
        try:
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=3000)
                return True
        except Exception:
            pass
    return False

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--room-type", default=None, help='e.g. "Living Room" (default: every room)')
    ap.add_argument("--limit", type=int, default=None, help="only the first N items (for a quick try)")
    ap.add_argument("--wait", type=float, default=6.0, help="seconds to wait for the model after pressing the button")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between items")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    args = ap.parse_args()

    df = pd.read_csv(CSV_IN)
    if args.room_type:
        df = df[df["room_type"] == args.room_type]
    df = df.drop_duplicates("item_id")
    if args.limit:
        df = df.head(args.limit)
    OUT.mkdir(exist_ok=True)
    DEBUG.mkdir(exist_ok=True)

    new_file = not PROBE.exists()
    fh = open(PROBE, "a", newline="", encoding="utf-8")
    w = csv.writer(fh)
    if new_file:
        w.writerow(["item_id", "name", "has_3d", "clicked_3d_button", "file", "all_glb_urls"])

    have = failed = skipped = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed)
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1366, "height": 900}, locale="en-US")
        for i, r in enumerate(df.itertuples(), 1):
            dest = OUT / f"{r.item_id}.glb"
            if dest.exists():
                skipped += 1
                continue
            found = {}
            page = ctx.new_page()
            page.on("response", lambda resp: found.__setitem__(resp.url, resp) if is_model(resp.url, resp.headers.get("content-type", "")) else None)
            clicked, saved, err = False, "", ""
            try:
                page.goto(r.link, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(1500)
                dismiss_cookies(page)
                page.wait_for_timeout(1000)
                clicked = click_3d(page)
                page.wait_for_timeout(int(args.wait * 1000) if clicked or not found else 1500)
                urls = list(found)
                best = pick(urls)
                if best:
                    try:
                        body = found[best].body()
                    except Exception:
                        body = ctx.request.get(best).body()
                    dest.write_bytes(body)
                    saved = dest.name
                if i <= 3:
                    page.screenshot(path=str(DEBUG / f"{r.item_id}.png"))
            except Exception as e:
                err = repr(e)
                failed += 1
            finally:
                page.close()
            urls = list(found)
            has = bool(saved)
            have += has
            w.writerow([r.item_id, r.name, has, clicked, saved, " | ".join(urls)])
            fh.flush()
            note = "3D model saved" if has else ("no 3D model" if not err else f"error {err}")
            print(f"[{i}/{len(df)}] {r.name} ({r.item_id}): {'button pressed, ' if clicked else 'no 3D button, '}{note}")
            time.sleep(args.delay)
        browser.close()
    fh.close()

    print(f"\n{have} items with a 3D model this run, {skipped} already downloaded, {failed} errors.")
    print(f"Full list: {PROBE}")
    if have == 0:
        print("None found. Re-run with --headed --limit 3 to watch, and send me datasets/probe_debug/*.png.")

if __name__ == "__main__":
    main()