import json
import os
from collections import deque
from pathlib import Path
import numpy as np
import pandas as pd
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from api import agent_engine
from api.catalog_api import catalog as catalog_endpoint

CSV = Path(__file__).resolve().parents[1] / "datasets" / "catalog.csv"
CELL_CM = 30
TARGET_ITEMS = 5
MAX_PRICE_FRAC = 0.6
UTIL_BAND = (0.25, 0.45)
STYLES = ["modern", "cozy", "minimal", "classic"]

app = FastAPI(title="SpaceSync layout API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])
IMG_DIR = Path(__file__).resolve().parents[1] / "datasets" / "item_images"
IMG_DIR.mkdir(exist_ok=True)
app.mount("/item-images", StaticFiles(directory=IMG_DIR), name="item-images")

MODEL_DIR = Path(__file__).resolve().parents[1] / "datasets" / "item_models"
MODEL_DIR.mkdir(exist_ok=True)
app.mount("/item-models", StaticFiles(directory=MODEL_DIR), name="item-models")

# On the hosted server the photos/models aren't on disk; they're in Supabase Storage.
# MEDIA_BASE_URL is the public bucket address, and media_manifest.json (written by
# datasets/upload_media.py) lists which items have a photo or a 3D model there.
MEDIA_BASE_URL = os.environ.get("MEDIA_BASE_URL", "").rstrip("/")
MANIFEST = Path(__file__).resolve().parents[1] / "datasets" / "media_manifest.json"
_media = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
REMOTE = {folder: set(ids) for folder, ids in _media.items()}

def media_url(request: Request, item_id, local_dir: Path, route: str, folder: str, ext: str) -> str | None:
    if (local_dir / f"{item_id}{ext}").exists():  # local file wins (development)
        return f"{str(request.base_url).rstrip('/')}/{route}/{item_id}{ext}"
    if MEDIA_BASE_URL and str(item_id) in REMOTE.get(folder, ()):
        return f"{MEDIA_BASE_URL}/{folder}/{item_id}{ext}"
    return None

def model_url(request: Request, item_id) -> str | None:
    return media_url(request, item_id, MODEL_DIR, "item-models", "models", ".glb")

def image_url(request: Request, item_id) -> str | None:
    return media_url(request, item_id, IMG_DIR, "item-images", "images", ".jpg")

@app.get("/catalog")
def catalog(request: Request, room_type: str):
    items = catalog_endpoint(room_type)
    for it in items:
        it["image_url"] = image_url(request, it["item_id"])
        it["model_url"] = model_url(request, it["item_id"])
    return items

class RoomRequest(BaseModel):
    widthCm: float
    depthCm: float
    roomType: str
    theme: str
    budgetUsd: float

def _clamp(n, lo, hi):
    return max(lo, min(hi, n))

def _reach_frac(grid, door):
    rows, cols = grid.shape
    free = grid == 0
    total = int(free.sum())
    if total == 0:
        return 0.0
    seen = np.zeros_like(free, dtype=bool)
    seen[door] = True
    q, count = deque([door]), 1
    while q:
        r, c = q.popleft()
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and free[nr, nc] and not seen[nr, nc]:
                seen[nr, nc] = True
                count += 1
                q.append((nr, nc))
    return count / total

def build_layout(req: RoomRequest, df: pd.DataFrame) -> dict:
    cols = int(_clamp(round(req.widthCm / CELL_CM), 6, 30))
    rows = int(_clamp(round(req.depthCm / CELL_CM), 6, 30))
    grid = np.zeros((rows, cols), dtype=np.int8)
    door = (rows - 1, cols // 2)
    door_cells = {door, (rows - 2, cols // 2)}

    items = df[df["room_type"] == req.roomType].copy()
    items["sim"] = np.where(items["style_tag"] == req.theme, 1.0, 0.1 / 0.7)
    items = items[items["price_usd"] <= MAX_PRICE_FRAC * req.budgetUsd]
    items = items.sort_values(["sim", "price_usd"], ascending=[False, True])

    def legal(x, y, w, h):
        if x + w > rows or y + h > cols or grid[x : x + w, y : y + h].any():
            return False
        return not any(x <= r < x + w and y <= c < y + h for r, c in door_cells)

    placed, spend, used = [], 0.0, set()
    for r in items.itertuples():
        if len(placed) >= TARGET_ITEMS:
            break
        if r.category in used or spend + r.price_usd > req.budgetUsd:
            continue
        # Real size in grid cells. (This used to be capped at half the room, which squeezed
        # a 137x191 cm bed into 150x150 cm; now an item that doesn't fit is simply skipped.)
        w0 = max(1, round(r.depth_cm / CELL_CM))
        h0 = max(1, round(r.width_cm / CELL_CM))
        spot = None
        for rotated in (False, True):
            w, h = (h0, w0) if rotated else (w0, h0)
            spots = sorted(
                ((x, y) for x in range(rows - w + 1) for y in range(cols - h + 1)),
                key=lambda p: (min(p[0], p[1], rows - (p[0] + w), cols - (p[1] + h)), p),
            )
            for x, y in spots:
                if legal(x, y, w, h):
                    spot = (x, y, w, h, rotated)
                    break
            if spot:
                break
        if not spot:
            continue
        x, y, w, h, rotated = spot
        grid[x : x + w, y : y + h] = 1
        spend += float(r.price_usd)
        used.add(r.category)
        placed.append(
            dict(
                item_id=str(r.item_id), name=r.name, category=r.category,
                x=x, y=y, w=w, h=h, rotated=rotated,
                price_usd=float(r.price_usd), style=r.style_tag, height_cm=float(r.height_cm),
            )
        )
    return package(req, "rules", rows, cols, grid, door, placed, 0.0)

def package(req, engine, rows, cols, grid, door, placed, collision_rate):
    spend = float(sum(p["price_usd"] for p in placed))
    util = float(grid.mean())
    walk = _reach_frac(grid, door)
    style_sim = float(np.mean([1.0 if p["style"] == req.theme else 0.1 / 0.7 for p in placed])) if placed else 0.0
    lo, hi = UTIL_BAND
    band = 1.0 if lo <= util <= hi else max(0.0, 1.0 - (lo - util if util < lo else util - hi) / 0.25)
    over = max(0.0, spend - req.budgetUsd) / req.budgetUsd
    return {
        "engine": engine,
        "room": {"rows": rows, "cols": cols, "cell_cm": CELL_CM},
        "theme": req.theme,
        "budget_usd": req.budgetUsd,
        "spend_usd": spend,
        "items": placed,
        "scores": {
            "layout": round(100 * (0.6 * walk + 0.4 * band)),
            "style": round(100 * style_sim),
            "budget": round(100 * max(0.0, 1.0 - 3.0 * over)),
        },
        "metrics": {
            "utilization": util,
            "walkway_connectivity": walk,
            "style_similarity": style_sim,
            "collision_rate": collision_rate,
        },
    }

def build_agent_layout(req: RoomRequest) -> dict:
    out = agent_engine.run_agent(req)
    rows, cols = out["rows"], out["cols"]
    grid = np.zeros((rows, cols), dtype=np.int8)
    for p in out["placed"]:
        grid[p["x"] : p["x"] + p["w"], p["y"] : p["y"] + p["h"]] = 1
    res = package(req, "agents", rows, cols, grid, (rows - 1, cols // 2), out["placed"], out["collision_rate"])
    res["agent"] = out["agent_label"]
    return res

def with_photos(request: Request, res: dict) -> dict:
    for it in res["items"]:
        it["image_url"] = image_url(request, it["item_id"])
        it["model_url"] = model_url(request, it["item_id"])
    return res

@app.post("/layout")
def layout(req: RoomRequest, request: Request):
    return with_photos(request, layout(req))

def layout(req: RoomRequest) -> dict:
    reason = agent_engine.unavailable_reason(req)
    if reason is None:
        try:
            return build_agent_layout(req)
        except Exception as e:
            reason = f"the agent failed ({type(e).__name__}: {e})"
    print(f"[layout] using the hand-coded rules because {reason}")
    out = build_layout(req, pd.read_csv(CSV))
    out["fallback_reason"] = reason
    return out