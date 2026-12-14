import os
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_DIR = ROOT / "environment"
MODEL_DIR = ENV_DIR / "models"
for _p in (ENV_DIR, ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

GRID = 10
CELL_CM = 30
MIN_CELLS, MAX_CELLS = 6, 30
BUDGET_RANGE = (1500.0, 2500.0)
_loaded = {}
_catalogs = {}


def slug(room):
    return room.lower().replace(" ", "_")

#new function i added bc i am no longer training on living room only, more rooms have been added. 
def find_model(room):
    s = slug(room)
    candidates = [("multi", sorted(MODEL_DIR.glob(f"mappo_seq_{s}_s*.pt"))),
                  ("multi", sorted(MODEL_DIR.glob(f"ippo_seq_{s}_s*.pt"))),
                  ("single", sorted(MODEL_DIR.glob(f"ppo_seq_{s}_s*.zip")))]
    for kind, files in candidates:
        if files:
            return files[0], kind
    if room == "Living Room":
        override = os.environ.get("SPACESYNC_AGENT_MODEL")
        legacy = [Path(override)] if override else []
        legacy += sorted(ENV_DIR.glob("mappo_seq*.pt")) + sorted(ENV_DIR.glob("ippo_seq*.pt")) + [ENV_DIR / "ppo_seq_s0.zip"]
        for f in legacy:
            if f.exists():
                return f, ("single" if f.suffix == ".zip" else "multi")
    return None, None

def unavailable_reason(req):
    path, _ = find_model(req.roomType)
    if path is None:
        return f"no trained agent file was found for {req.roomType}"
    if not (BUDGET_RANGE[0] <= req.budgetUsd <= BUDGET_RANGE[1]):
        return "the agent only knows budgets from $1,500 to $2,500"
    from catalog import STYLES
    if req.theme not in STYLES:
        return f"unknown theme {req.theme!r}"
    return None

def get_catalog(room):
    if room not in _catalogs:
        from catalog import load_catalog
        _catalogs[room] = load_catalog(room)
    return _catalogs[room]

def load(path, kind, room):
    key = (str(path), path.stat().st_mtime)
    if key not in _loaded:
        if kind == "single":
            from stable_baselines3 import PPO
            _loaded[key] = ("single", PPO.load(str(path), device="cpu"), "the trained single agent", None)
        else:
            from train_benchmarl import load_saved_policy
            policy, saved = load_saved_policy(str(path), get_catalog(room))
            _loaded[key] = ("multi", policy, f"the trained {saved['algo'].upper()} agents", saved["env_kwargs"])
    return _loaded[key]

def play(room, req):
    from catalog import STYLES
    path, kind = find_model(room)
    cat = get_catalog(room)
    kind, model, label, env_kwargs = load(path, kind, room)
    seed = zlib.crc32(f"{room}|{req.theme}|{round(req.budgetUsd)}".encode()) % (2**31)
    options = {"user_style": STYLES.index(req.theme), "budget": float(req.budgetUsd)}

    if kind == "single":
        from spacesync_seq_env import SingleAgentSeq
        env = SingleAgentSeq(cat, room_size=GRID)
        obs, _ = env.reset(seed=seed, options=options)
        info, done, steps = {}, False, 0
        while not done and steps < 60:
            action, _ = model.predict(obs, deterministic=True)
            obs, _, term, trunc, info = env.step(action)
            done, steps = term or trunc, steps + 1
        return env.env, info, label

    from spacesync_seq_env import STYLE_AGENT, SpaceSyncSeqEnv
    from train_benchmarl import pick_actions
    game = SpaceSyncSeqEnv(cat, **env_kwargs)
    obs, _ = game.reset(seed=seed, options=options)
    info, steps = {}, 0
    while game.agents and steps < 60:
        obs, _, _, _, info_all = game.step(pick_actions(model, obs, deterministic=True))
        info = info_all.get(STYLE_AGENT, {}) or info
        steps += 1
    return game, info, label


def fit_to_room(items, rows, cols):
    door = {(rows - 1, cols // 2), (rows - 2, cols // 2)}
    taken = set()

    def free(x, y, w, h):
        if x < 0 or y < 0 or x + w > rows or y + h > cols:
            return False
        cells = {(i, j) for i in range(x, x + w) for j in range(y, y + h)}
        return not (cells & taken) and not (cells & door)

    out = []
    for p in items:
        best = None
        for flip in (False, True):
            w, h = (p["h"], p["w"]) if flip else (p["w"], p["h"])
            cx = (p["x"] + p["w"] / 2) / GRID * rows
            cy = (p["y"] + p["h"] / 2) / GRID * cols
            tx = min(max(round(cx - w / 2), 0), max(rows - w, 0))
            ty = min(max(round(cy - h / 2), 0), max(cols - h, 0))
            for x in range(rows - w + 1):
                for y in range(cols - h + 1):
                    if free(x, y, w, h):
                        d = abs(x - tx) + abs(y - ty) + (0.5 if flip else 0)
                        if best is None or d < best[0]:
                            best = (d, x, y, w, h, flip)
        if best is None:
            continue
        _, x, y, w, h, flip = best
        taken |= {(i, j) for i in range(x, x + w) for j in range(y, y + h)}
        out.append({**p, "x": x, "y": y, "w": w, "h": h, "rotated": (not p["rotated"]) if flip else p["rotated"]})
    return out


def run_agent(req):
    room = req.roomType
    cat = get_catalog(room)
    game, info, label = play(room, req)

    heights = {str(r.item_id): float(r.height_cm) for r in cat.itertuples()}
    placed = []
    for p in game.get_layout():
        placed.append(
            dict(
                item_id=str(p["item_id"]), name=p["name"], category=p["category"],
                x=int(p["x"]), y=int(p["y"]), w=int(p["w"]), h=int(p["h"]),
                rotated=not bool(p["rotated"]),
                price_usd=float(p["price_usd"]), style=p["style"], height_cm=heights.get(str(p["item_id"]), 0.0),
            )
        )
    cols = max(MIN_CELLS, min(MAX_CELLS, round(req.widthCm / CELL_CM)))
    rows = max(MIN_CELLS, min(MAX_CELLS, round(req.depthCm / CELL_CM)))
    if (rows, cols) != (GRID, GRID):
        placed = fit_to_room(placed, rows, cols)
    return dict(placed=placed, rows=rows, cols=cols, collision_rate=float(info.get("collision_rate", 0.0)), agent_label=label)