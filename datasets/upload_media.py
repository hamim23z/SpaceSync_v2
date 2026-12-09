# Upload item photos and 3D models to Supabase Storage, so the hosted API can link to them.
#
# Why: the photos (datasets/item_images) and 3D models (datasets/item_models) are gitignored,
# so they never reach the server. We upload them once to a public Supabase bucket and the
# API returns those links instead of local ones.
#
# Setup (once):
#   1. In Supabase: Storage > New bucket > name it "item-media" > turn on "Public bucket".
#   2. In the project folder, create a file called .env (it's gitignored) with:
#        SUPABASE_URL=https://<your-project>.supabase.co
#        SUPABASE_SERVICE_ROLE_KEY=<Project Settings > API Keys > service_role / secret key>
#      Never commit this key or paste it anywhere public: it can write to your whole project.
#
# Run from the project folder:  python datasets/upload_media.py
# Re-running is safe: files already in the bucket are skipped.
# After replacing photos (e.g. datasets/fetch_dataset_images.py), overwrite them with:
#   python datasets/upload_media.py --force-images
# It also writes datasets/media_manifest.json (which items have a photo / a 3D model),
# which the API reads to know which links exist.

import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "item-media"
FOLDERS = {"images": (ROOT / "datasets" / "item_images", ".jpg", "image/jpeg"),
           "models": (ROOT / "datasets" / "item_models", ".glb", "model/gltf-binary")}
MANIFEST = ROOT / "datasets" / "media_manifest.json"


def load_env(path=ROOT / ".env"):
    """Read KEY=value lines from .env into os.environ (so we don't need an extra library)."""
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))  # allow "x" or 'x'


def already_uploaded(base, headers, prefix):
    """Names of the files already in the bucket folder (Supabase lists 1000 at a time)."""
    names, offset = set(), 0
    while True:
        r = requests.post(f"{base}/storage/v1/object/list/{BUCKET}", headers=headers, timeout=30,
                          json={"prefix": prefix, "limit": 1000, "offset": offset})
        r.raise_for_status()
        page = r.json()
        names |= {f["name"] for f in page}
        if len(page) < 1000:
            return names
        offset += 1000


def main():
    load_env()
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not base or not key:
        raise SystemExit("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env first (see the top of this file).")
    headers = {"Authorization": f"Bearer {key}", "apikey": key}

    force = {"images"} if "--force-images" in sys.argv else set()
    manifest = {}
    for folder, (local_dir, ext, mime) in FOLDERS.items():
        files = sorted(local_dir.glob(f"*{ext}")) if local_dir.exists() else []
        done = set() if folder in force else already_uploaded(base, headers, folder)
        uploaded = 0
        for f in files:
            if f.name not in done:
                r = requests.post(f"{base}/storage/v1/object/{BUCKET}/{folder}/{f.name}",
                                  headers={**headers, "Content-Type": mime, "x-upsert": "true"},
                                  data=f.read_bytes(), timeout=120)
                r.raise_for_status()
                uploaded += 1
        manifest[folder] = sorted(f.stem for f in files)
        print(f"{folder}: {len(files)} local files, {uploaded} uploaded now, {len(files) - uploaded} were already there")

    MANIFEST.write_text(json.dumps(manifest))
    print(f"\nPublic links look like: {base}/storage/v1/object/public/{BUCKET}/images/<item_id>.jpg")
    print(f"Wrote {MANIFEST.name}. Set MEDIA_BASE_URL={base}/storage/v1/object/public/{BUCKET} on Render.")


if __name__ == "__main__":
    main()
