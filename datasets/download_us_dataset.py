# Download the IKEA US 2025 product list (about 50 MB) used by build_us_catalog.py.
# Source: https://huggingface.co/datasets/jeffreyszhou/ikea-us-products-2025 (MIT license)
# Run from the project folder:  python datasets/download_us_dataset.py
# The file is in .gitignore because it's too big for GitHub; everyone downloads their own copy.

from pathlib import Path

import requests

URL = "https://huggingface.co/datasets/jeffreyszhou/ikea-us-products-2025/resolve/main/products-us.jsonl"
OUT = Path(__file__).resolve().parent / "ikea_us_2025" / "products-us.jsonl"

if OUT.exists():
    print("Already downloaded:", OUT)
else:
    OUT.parent.mkdir(exist_ok=True)
    with requests.get(URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(OUT, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
    print("Saved", OUT, f"({OUT.stat().st_size / 1e6:.1f} MB)")
