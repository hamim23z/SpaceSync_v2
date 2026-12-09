# Download each catalog item's photo straight from the IKEA dataset's own image list.
#
# Why: the older script (fetch_item_images.py) opened each product page and took its main
# photo. Discontinued products redirect to a different product's page, so 254 items ended up
# with the same photo (an orange DYVLINGE swivel chair). The dataset lists the photo file
# that belongs to each product, so this can't happen here.
#
# Needs the dataset first:  python datasets/download_us_dataset.py
# Run from the project folder:  python datasets/fetch_dataset_images.py
# Then upload the new photos:  python datasets/upload_media.py --force-images

import hashlib
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "datasets" / "ikea_us_2025" / "products-us.jsonl"
CATALOG = ROOT / "datasets" / "catalog.csv"
OUT = ROOT / "datasets" / "item_images"
# The dataset stores names like "images-us/<file>.jpg"; IKEA serves them from here.
# "?f=s" asks for the small size (about 10-20 KB), plenty for the website's cards.
CDN = "https://www.ikea.com/us/en/images/products/{}?f=s"


def main():
    wanted = set(pd.read_csv(CATALOG)["item_id"].astype(str))
    photo = {}
    with open(DATASET, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            pid = str(d["product_id"])
            urls = [u for u in d.get("image_urls") or [] if u and u.endswith(".jpg")]
            if pid in wanted and urls:
                photo[pid] = urls[0].split("/", 1)[-1]  # first photo = the main product shot

    OUT.mkdir(exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"
    ok, failed, fresh = 0, [], set()
    for i, (pid, name) in enumerate(sorted(photo.items()), 1):
        try:
            r = session.get(CDN.format(name), timeout=30)
            r.raise_for_status()
            if not r.headers.get("content-type", "").startswith("image/"):
                raise ValueError("not an image")
            (OUT / f"{pid}.jpg").write_bytes(r.content)
            ok += 1
            fresh.add(pid)
        except Exception as e:  # keep the old photo (if any) when a download fails
            failed.append((pid, str(e)[:80]))
        if i % 100 == 0:
            print(f"{i}/{len(photo)} done")

    print(f"\n{ok} photos saved, {len(failed)} failed, {len(wanted - set(photo))} items have no photo in the dataset")
    for pid, err in failed[:20]:
        print("  failed:", pid, err)

    # Items we couldn't refresh may still have an old wrong photo from the redirect bug.
    # A photo shared by 10+ different items is that bug (real variants share 2-3 at most),
    # so delete it: the website then shows no photo instead of the wrong one.
    files = {f.stem: f for f in OUT.glob("*.jpg")}
    digest = {pid: hashlib.md5(f.read_bytes()).hexdigest() for pid, f in files.items()}
    shared = {h for h, n in Counter(digest.values()).items() if n >= 10}
    stale = [pid for pid in files if pid not in fresh and digest[pid] in shared]
    for pid in stale:
        files[pid].unlink()
    print(f"Deleted {len(stale)} old wrong photos; {len(files) - len(stale)} photos left")


if __name__ == "__main__":
    main()
