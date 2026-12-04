import argparse
import io
import re
import time
from pathlib import Path
import pandas as pd
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "datasets" / "catalog.csv"
OUT = ROOT / "datasets" / "item_images"
MAX_PX = 600
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36",
    "Accept-Language": "en",
}

OG_A = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]*content=["\']([^"\']+)["\']', re.I)
OG_B = re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:image["\']', re.I)
ANY = re.compile(r'https://[^"\'\s]+/images/products/[^"\'\s]+?\.(?:jpe?g|png)(?:\?[^"\'\s]*)?', re.I)

def find_photo_url(html: str):
    for rx in (OG_A, OG_B, ANY):
        m = rx.search(html)
        if m:
            return m.group(1) if rx is not ANY else m.group(0)
    return None

def save_small_jpg(raw: bytes, dest: Path):
    img = Image.open(io.BytesIO(raw))
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_PX, MAX_PX))
    img.save(dest, "JPEG", quality=85, optimize=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--room-type", default=None, help='e.g. "Living Room" (default: every room)')
    ap.add_argument("--delay", type=float, default=0.6, help="seconds to wait between items")
    args = ap.parse_args()

    df = pd.read_csv(CSV)
    if args.room_type:
        df = df[df["room_type"] == args.room_type]
    df = df.drop_duplicates("item_id")
    OUT.mkdir(exist_ok=True)

    ok = skipped = 0
    failed = []
    for i, r in enumerate(df.itertuples(), 1):
        dest = OUT / f"{r.item_id}.jpg"
        if dest.exists():
            skipped += 1
            continue
        try:
            page = requests.get(r.link, headers=HEADERS, timeout=20)
            page.raise_for_status()
            photo = find_photo_url(page.text)
            if not photo:
                raise ValueError("no photo address found on the page")
            img = requests.get(photo, headers=HEADERS, timeout=20)
            img.raise_for_status()
            save_small_jpg(img.content, dest)
            ok += 1
            print(f"[{i}/{len(df)}] OK    {r.name} ({r.item_id})")
        except Exception as e:
            failed.append((r.item_id, r.name, repr(e)))
            print(f"[{i}/{len(df)}] FAIL  {r.name} ({r.item_id}): {e!r}")
        time.sleep(args.delay)

    print(f"\ndownloaded {ok}, already had {skipped}, failed {len(failed)}")
    for item_id, name, why in failed:
        print(f"  {item_id} {name}: {why}")
    if failed:
        print("Run it again to retry the failed ones. If they keep failing, send me the lines above.")

if __name__ == "__main__":
    main()