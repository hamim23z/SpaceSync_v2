import os
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_DIR = ROOT / "environment"
for _p in (ENV_DIR, ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

ROOM_TYPE = "Living Room"
GRID = 10
CELL_CM = 30
BUDGET_RANGE = (1500.0, 2500.0)
_loaded = {}
_catalog = None

def find_model():
    override = os.environ.get("SPACESYNC_AGENT_MODEL")
    if override:
        p = Path(override)
        return (p, "single" if p.suffix == ".zip" else "multi") if p.exists() else (None, None)
    newest = lambda pattern: sorted(ENV_DIR.glob(pattern), key=lambda f: f.stat().st_mtime, reverse=True)
    for files, kind in ((newest("mappo_seq*.pt"), "multi"), (newest("ippo_seq*.pt"), "multi"), ([ENV_DIR / "ppo_seq_s0.zip"], "single")):
        for f in files:
            if f.exists():
                return f, kind
    return None, None

def unavailable_reason(req):
    path, _ = find_model()
    if path is None:
        return "no trained agent file was found in the environment folder"
    if req.roomType != ROOM_TYPE:
        return "the agent only knows living rooms"
    if round(req.widthCm / CELL_CM) != GRID or round(req.depthCm / CELL_CM) != GRID:
        return "the agent only knows rooms about 3 m by 3 m"
    if not (BUDGET_RANGE[0] <= req.budgetUsd <= BUDGET_RANGE[1]):
        return "the agent only knows budgets from $1,500 to $2,500"
    from catalog import STYLES
    if req.theme not in STYLES:
        return f"unknown theme {req.theme!r}"
    return None

def get_catalog():
    global _catalog
    if _catalog is None:
        from catalog import load_catalog
        _catalog = load_catalog(ROOM_TYPE)
    return _catalog


def load(path, kind):
    key = (str(path), path.stat().st_mtime)
    if key not in _loaded:
        cat = get_catalog()
        if kind == "single":
            from stable_baselines3 import PPO
            _loaded[key] = ("single", PPO.load(str(path), device="cpu"), "the trained single agent", None)
        else:
            from train_benchmarl import load_saved_policy
            policy, saved = load_saved_policy(str(path), cat)
            label = f"the trained {saved['algo'].upper()} agents"
            _loaded[key] = ("multi", policy, label, saved["env_kwargs"])
    return _loaded[key]


def run_agent(req):
    from catalog import STYLES

    path, kind = find_model()
    cat = get_catalog()
    kind, model, label, env_kwargs = load(path, kind)
    seed = zlib.crc32(f"{req.theme}|{round(req.budgetUsd)}".encode()) % (2**31)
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
        game = env.env
    else:
        from spacesync_seq_env import STYLE_AGENT, SpaceSyncSeqEnv
        from train_benchmarl import pick_actions
        game = SpaceSyncSeqEnv(cat, **env_kwargs)
        obs, _ = game.reset(seed=seed, options=options)
        info, steps = {}, 0
        while game.agents and steps < 60:
            obs, _, _, _, info_all = game.step(pick_actions(model, obs, deterministic=True))
            info = info_all.get(STYLE_AGENT, {}) or info
            steps += 1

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
    return dict(placed=placed, rows=GRID, cols=GRID, collision_rate=float(info.get("collision_rate", 0.0)), agent_label=label)