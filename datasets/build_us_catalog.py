# Build the SpaceSync catalog from the IKEA US 2025 dataset.
#
# Why a new source: the old Kaggle file came from IKEA's Saudi site and has no bathroom
# or kitchen furniture at all. This dataset (Hugging Face: jeffreyszhou/ikea-us-products-2025,
# MIT license) has 30,511 US products with prices already in USD.
#
# Setup (once): python datasets/download_us_dataset.py
# Run from the project folder:  python datasets/build_us_catalog.py
# Input:  datasets/ikea_us_2025/products-us.jsonl
# Output: datasets/catalog_us_full.csv  (every usable item, with room/slot/size)
#         datasets/catalog.csv          (the curated catalog the env, API and website use)

import re
import sys
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from catalog import STYLES

CATALOG = Path("datasets/catalog.csv")

RAW = "datasets/ikea_us_2025/products-us.jsonl"
CM_PER_INCH = 2.54

# ---------------------------------------------------------------------------
# Rooms and slots.
# Each slot = (top-level IKEA categories it may come from, regex on the product type).
# The regex is checked against the lowercase product type, e.g. "bathroom vanity with drawers".
# An item can land in more than one room (a bookcase fits a living room and an office).
# ---------------------------------------------------------------------------
SOFAS = "Sofas & armchairs"
TABLES = "Tables & chairs"
DESKS = "Desk & desk chairs"
BEDS = "Beds & mattresses"
STORAGE = "Storage & organization"
KIDS = "Baby & kids"
OUTDOOR = "Outdoor"
BATH = "Bathroom: furniture, supplies & more"
KITCHEN = "Kitchen, appliances & supplies"

ROOM_SLOTS = {
    "Living Room": {
        "sofa": ([SOFAS], r"^(sofa|loveseat|sectional|sleeper sofa|sofa with chaise|sofa w chaise|corner sectional)\b"),
        "armchair": ([SOFAS, TABLES], r"^(armchair|rocking chair|chaise)$"),
        "ottoman": ([SOFAS], r"^(ottoman|ottoman with storage|footstool|pouffe)$"),
        "coffee table": ([TABLES], r"^coffee table"),
        "side table": ([TABLES], r"^(side table|nesting tables)"),
        "tv bench": ([STORAGE], r"^(tv bench|tv unit|tv storage)"),
        "bookcase": ([STORAGE], r"^(bookcase|shelving unit|shelf unit)\b(?!.*door)"),
    },
    "Bedroom": {
        "bed": ([BEDS], r"^(bed frame|upholstered bed frame|four-poster bed frame|high bed frame|daybed)"),
        "wardrobe": ([STORAGE], r"^(wardrobe|wardrobe combination|wardrobe with)"),
        "chest of drawers": ([STORAGE, BEDS], r"^(\d+-drawer chest|chest of \d+ drawers|chest of drawers|dresser)"),
        "bedside table": ([STORAGE, BEDS], r"^(nightstand|bedside table)"),
    },
    "Dining Room": {
        "dining table": ([TABLES], r"^(table|dining table|extendable table|gateleg table|drop-leaf table)$"),
        "dining chair": ([TABLES], r"^(chair|folding chair|chair with armrests)$"),
        "dining set": ([TABLES], r"^table and \d+ (chairs|armchairs)"),
        "sideboard": ([STORAGE, TABLES], r"^(sideboard|buffet|console table)"),
        "display cabinet": ([STORAGE], r"^(glass-door cabinet|cabinet with glass doors|storage combination w/glass doors)"),
    },
    "Office": {
        "desk": ([DESKS], r"^(desk|desk sit/stand|gaming desk)$"),
        "office chair": ([DESKS], r"^(office chair|swivel chair|office chair with armrests|gaming chair)"),
        "bookcase": ([STORAGE], r"^(bookcase|shelving unit|shelf unit)\b(?!.*door)"),
        "filing cabinet": ([DESKS, STORAGE], r"^(drawer unit|filing cabinet|cabinet with sliding doors)"),
    },
    "Kitchen": {
        "base cabinet": ([KITCHEN], r"^base (cabinet|cab)\b"),
        "wall cabinet": ([KITCHEN], r"^wall cabinet"),
        "high cabinet": ([KITCHEN], r"^high (cabinet|cab|cb)\b"),
        "kitchen island": ([KITCHEN], r"^(kitchen island|kitchen cart|utility cart|island)"),
        "bar stool": ([TABLES, KITCHEN], r"^bar stool"),
        "bar table": ([TABLES, KITCHEN], r"^bar table"),
    },
    "Bathroom": {
        "vanity": ([BATH], r"(vanity)"),
        "wall cabinet": ([BATH], r"^(wall cabinet|mirror cabinet)"),
        "high cabinet": ([BATH], r"^high cabinet"),
        "storage": ([BATH], r"^(storage combination|shelf unit|shelving unit)"),
        "stool": ([BATH], r"^(stool|bench)"),
    },
    "Kids Room": {
        "bed": ([KIDS, BEDS], r"^(crib|loft bed|bunk bed|ext bed frame|extendable bed|junior bed)"),
        "chair": ([KIDS], r"^(junior chair|children's chair|child's chair)"),
        "desk": ([KIDS], r"^(desk|children's table|child's table)"),
        "storage": ([KIDS], r"^(storage combination|wardrobe|wall storage|bookcase|changing table)"),
    },
    "Outdoor": {
        "table": ([OUTDOOR], r"^table$"),
        "chair": ([OUTDOOR], r"^(chair|armchair|folding chair)$"),
        "sofa": ([OUTDOOR], r"(sofa|loveseat|sectional|conversation set)"),
    },
}

# How to read a title with only TWO numbers, like 'vanity, 36x32 3/8"'.
# Tables and desks are measured width x depth. Upright furniture is width x height,
# so its depth is missing and gets filled from the slot's median later.
TWO_NUMBERS_ARE_WIDTH_HEIGHT = {
    "vanity", "wall cabinet", "high cabinet", "base cabinet", "storage", "wardrobe",
    "bookcase", "chest of drawers", "tv bench", "sideboard", "display cabinet", "filing cabinet",
}

# US bed sizes (mattress width x length, cm). The frame is a bit larger; good enough for a 30 cm grid.
BED_SIZES_CM = {
    "California King": (183, 213), "King": (193, 203), "Queen": (152, 203),
    "Full": (137, 191), "Twin": (97, 191), "Crib": (71, 132),
}

# Sofas and chairs usually have no size in the title. These are typical IKEA sizes
# (estimates), used only when nothing better exists, and flagged as size_source="typical".
TYPICAL_SIZE_CM = {
    "sofa": (200, 90, 85), "armchair": (80, 85, 85), "dining chair": (45, 52, 85),
    "office chair": (68, 68, 110), "bar stool": (45, 50, 100), "chair": (40, 40, 60),
    "stool": (40, 30, 45),
    "ottoman": (60, 60, 45),
}
# Last-resort heights (cm) for slots where no title gives a height (e.g. beds are sold by mattress size).
TYPICAL_HEIGHT_CM = {"bed": 100, "side table": 50, "coffee table": 45, "dining table": 75, "desk": 75,
                     "table": 73, "dining set": 75, "bar table": 100, "kitchen island": 90}
DEFAULT_HEIGHT_CM = 75

# Words that make a product a part or accessory even if its type matched a slot.
# Rule A: starts with one of these ("cover for sofa", "pair of sliding doors").
PART_STARTS = r"^(cover|pair of|set of|frame for|leg|knob|handle|hinge)\b"
# Rule B: ends with one of these, unless it says "with"/"w" ("wall cabinet with door" is a cabinet).
PART_ENDS = r"\b(cover|door|front|panel|legs?|cushion|pad|shelf)$"
SAYS_WITH = r"\b(with|w)\b"

# Style tag from the colour and material words (a heuristic, not ground truth).
STYLE_KEYWORDS = {
    "classic": {"stain", "stained", "antique", "veneer", "oak", "walnut", "brown", "black-brown"},
    "cozy": {"beige", "rattan", "bamboo", "pine", "pink", "yellow", "red", "green", "blue", "linen", "wicker"},
    "modern": {"black", "anthracite", "gray", "grey", "chrome", "glass", "metal", "steel",
               "stainless", "galvanized", "gold", "concrete", "dark"},
    "minimal": {"white", "ash", "birch", "beech", "light"},
}
assert set(STYLE_KEYWORDS) == set(STYLES)

# Curation: per slot, keep up to PER_GROUP items for every (price tier x style) pair.
# 3 tiers x 4 styles x 4 = up to 48 per slot; the professor asked for 1,000+ items in total.
PER_GROUP = 4
TIERS = ["budget", "mid", "premium"]


# ---------------------------------------------------------------------------
# Step 1: load and split the title into name / product type / colour / size.
# 'HEMNES Bathroom vanity with drawers, white, 36x323/8" - IKEA US'
#    name='HEMNES', product_type='Bathroom vanity with drawers', color='white', size='36x323/8"'
# ---------------------------------------------------------------------------
df = pd.read_json(RAW, lines=True)
print("Raw products:", len(df))

df["top"] = df["category_tree"].str[1]
title = df["title"].str.replace(" - IKEA US", "", regex=False)
parts = title.str.extract(r"^((?:[A-ZÅÄÖÆØÜÉ0-9\-]+(?:\s*/\s*)?)+)\s+(.*)$")
df["name"] = parts[0].str.strip()
pieces = parts[1].str.split(", ")
df["product_type"] = pieces.str[0].str.strip()
df["color"] = pieces.str[1].where(pieces.str.len() > 2, "")
df["size_text"] = pieces.str[-1].where(pieces.str.len() > 1, "")
df = df.dropna(subset=["name", "product_type"])


# ---------------------------------------------------------------------------
# Step 2: decide room and slot.
# ---------------------------------------------------------------------------
def find_slots(row):
    ptype = row["product_type"].lower()
    if re.search(PART_STARTS, ptype) or (re.search(PART_ENDS, ptype) and not re.search(SAYS_WITH, ptype)):
        return []
    hits = []
    for room, slots in ROOM_SLOTS.items():
        for slot, (tops, pattern) in slots.items():
            if row["top"] in tops and re.search(pattern, ptype):
                hits.append((room, slot))
                break  # first matching slot in this room wins
    return hits


df["room_slot"] = df.apply(find_slots, axis=1)
df = df[df["room_slot"].str.len() > 0].explode("room_slot")
df["room_type"] = df["room_slot"].str[0]
df["slot"] = df["room_slot"].str[1]
print("Items that fit a room slot:", df["product_id"].nunique(), "| rows:", len(df))


# ---------------------------------------------------------------------------
# Step 3: read sizes. Titles squash fractions together: '323/8' means 32 3/8 inches.
# ---------------------------------------------------------------------------
UNICODE_FRACTIONS = {"¼": 0.25, "½": 0.5, "¾": 0.75, "⅛": 0.125, "⅜": 0.375, "⅝": 0.625, "⅞": 0.875}


def inches(token):
    """'323/8' -> 32.375, '14 ¼' -> 14.25, '30' -> 30.0, '11/8' -> 1.125"""
    token = token.strip()
    for ch, val in UNICODE_FRACTIONS.items():
        if ch in token:
            whole = token.replace(ch, "").strip()
            return (float(whole) if whole else 0.0) + val
    if re.fullmatch(r"\d+ \d+/\d+", token):  # '15 3/4' (some titles put a space)
        whole, frac = token.split()
        return float(whole) + inches(frac)
    m = re.fullmatch(r"(\d*)/(\d+)", token)
    if m:
        # IKEA writes 32 3/8 as '323/8', so the whole number and the numerator are glued
        # together. The numerator is smaller than the denominator, so try a 2-digit one
        # first ('1011/16' -> 10 11/16), then 1 digit ('707/8' -> 70 7/8, not 7 07/8).
        digits, den = m.group(1), int(m.group(2))
        for n in (2, 1):
            num = digits[-n:]
            if len(digits) >= n and not num.startswith("0") and int(num) < den:
                whole = digits[:-n]
                return (float(whole) if whole else 0.0) + int(num) / den
        return None
    return float(token) if re.fullmatch(r"\d+(\.\d+)?", token) else None


def parse_size(row):
    """Return (width, depth, height) in cm, any of them possibly None, plus where they came from."""
    text = row["size_text"]
    for bed, (w, d) in BED_SIZES_CM.items():
        if re.search(rf"\b{bed}\b", text):
            return w, d, None, "bed size"
    if not text.endswith('"'):
        return None, None, None, None
    nums = [inches(t) for t in text.rstrip('"').split("x")]
    if any(n is None for n in nums):
        return None, None, None, None
    cm = [round(n * CM_PER_INCH, 1) for n in nums]
    if len(cm) == 3:
        return cm[0], cm[1], cm[2], "title"
    if len(cm) == 2:
        if row["slot"] in TWO_NUMBERS_ARE_WIDTH_HEIGHT:
            return cm[0], None, cm[1], "title"
        return cm[0], cm[1], None, "title"
    return None, None, None, None


sizes = df.apply(lambda r: pd.Series(parse_size(r), index=["width_cm", "depth_cm", "height_cm", "size_source"]), axis=1)
df = pd.concat([df, sizes], axis=1)
for col in ["width_cm", "depth_cm", "height_cm"]:
    df[col] = pd.to_numeric(df[col])

# Fill gaps: first the median of the same room+slot (from items whose title had that number),
# then the typical size table. Every filled value is flagged.
df["size_imputed"] = False
for i, col in enumerate(["width_cm", "depth_cm", "height_cm"]):
    med = df.groupby(["room_type", "slot"])[col].transform("median")
    gap = df[col].isna()
    df.loc[gap & med.notna(), "size_imputed"] = True
    df[col] = df[col].fillna(med)
    typical = df["slot"].map(lambda s: TYPICAL_SIZE_CM.get(s, (np.nan,) * 3)[i])
    gap = df[col].isna() & typical.notna()
    df.loc[gap, "size_imputed"] = True
    df.loc[gap & df["size_source"].isna(), "size_source"] = "typical"
    df[col] = df[col].fillna(typical)

df = df.dropna(subset=["width_cm", "depth_cm", "price"])
# Under 20 cm a side is usually an accessory. Wall cabinets are the exception:
# they hang on the wall and are often only 15 cm deep.
min_depth = np.where(df["slot"] == "wall cabinet", 10, 20)
df = df[(df["width_cm"] >= 20) & (df["depth_cm"] >= min_depth) & (df["price"] > 0)]
df["height_imputed"] = df["height_cm"].isna()
df["height_cm"] = df["height_cm"].fillna(df.groupby(["room_type", "slot"])["height_cm"].transform("median"))
df["height_cm"] = df["height_cm"].fillna(df["slot"].map(TYPICAL_HEIGHT_CM)).fillna(DEFAULT_HEIGHT_CM)
print("Rows with usable size and price:", len(df))


# ---------------------------------------------------------------------------
# Step 4: style tag from colour + materials.
# ---------------------------------------------------------------------------
def fold(s):
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()


def tag_style(row):
    text = fold(row["color"]) + " " + fold(" ".join(row["materials"] or []))
    tokens = re.findall(r"[a-z]+(?:-[a-z]+)?", text)
    scores = {s: sum(t in kw for t in tokens) for s, kw in STYLE_KEYWORDS.items()}
    best = max(scores.values())
    if best == 0:
        return "minimal", "default"
    return next(s for s in STYLE_KEYWORDS if scores[s] == best), "keywords"


df[["style_tag", "style_source"]] = df.apply(lambda r: pd.Series(tag_style(r)), axis=1)

df = df.rename(columns={"product_id": "item_id", "price": "price_usd", "source_url": "link", "top": "ikea_category"})
# "category" is what the env and the API group by (one sofa, one coffee table, ...).
# IKEA US categories are too broad for that (every bathroom item shares one), so use the slot.
df["category"] = df["slot"].str.capitalize()
df["description"] = df["title"].str.replace(" - IKEA US", "", regex=False)
df["other_colors"] = df.duplicated(["room_type", "name", "product_type"], keep=False)
df["source"] = "ikea_us_2025"
df.to_csv("datasets/catalog_us_full.csv", index=False,
          columns=["room_type", "slot", "item_id", "name", "category", "ikea_category", "product_type", "description", "color",
                   "price_usd", "width_cm", "depth_cm", "height_cm", "size_source", "size_imputed",
                   "height_imputed", "style_tag", "style_source", "other_colors", "link", "source"])
print("Saved datasets/catalog_us_full.csv")


# ---------------------------------------------------------------------------
# Step 5: curate. For each slot, split prices into 3 tiers and keep up to PER_GROUP
# items for each (tier, style) pair, closest to that group's median price.
# That guarantees every style shows up wherever the data has it.
# ---------------------------------------------------------------------------
sized = df.copy()  # every row with its sizes, before near-duplicates are dropped
# Same product in another colour is a near-duplicate; keep one per name + type + style.
df = df.sort_values("price_usd").drop_duplicates(["room_type", "slot", "name", "product_type", "style_tag"])

picks = []
for (room, slot), items in df.groupby(["room_type", "slot"]):
    if len(items) >= 3:
        items = items.assign(tier=pd.qcut(items["price_usd"].rank(method="first"), 3, labels=TIERS).astype(str))
    else:
        items = items.assign(tier="all")
    for _, group in items.groupby(["tier", "style_tag"]):
        dist = (group["price_usd"] - group["price_usd"].median()).abs()
        picks.append(group.loc[dist.nsmallest(PER_GROUP).index])

cat = pd.concat(picks)
cat["price_sar"] = np.nan  # kept for the old schema; US data has no riyal price
cat["size_from_description"] = cat["size_source"].eq("title")
cat["size_note"] = cat["size_source"].fillna("") + np.where(cat["size_imputed"], "; some sizes filled from slot median", "")
columns = [
    "room_type", "slot", "tier", "item_id", "name", "category", "ikea_category", "product_type", "description",
    "price_usd", "price_sar", "width_cm", "depth_cm", "height_cm", "height_imputed",
    "style_tag", "style_source", "size_from_description", "size_note", "other_colors", "link", "source",
]
# Keep the items already in catalog.csv, so their ids (and the photos and 3D models saved
# under those ids) stay the same, and only refresh their sizes. Picking afresh can swap an
# item for the same product in another colour. Pass --new-picks to pick from scratch.
if CATALOG.exists() and "--new-picks" not in sys.argv:
    kept = pd.read_csv(CATALOG)
    size_cols = ["width_cm", "depth_cm", "height_cm", "height_imputed", "size_from_description", "size_note"]
    sized["size_from_description"] = sized["size_source"].eq("title")
    sized["size_note"] = sized["size_source"].fillna("") + np.where(sized["size_imputed"], "; some sizes filled from slot median", "")
    fresh = sized.drop_duplicates(["room_type", "item_id"]).set_index(["room_type", "item_id"])[size_cols]
    kept = kept.set_index(["room_type", "item_id"])
    found = kept.index.isin(fresh.index)
    kept.loc[found, size_cols] = fresh.loc[kept.index[found]].values
    print(f"Kept the {len(kept)} rows already in catalog.csv; refreshed sizes for {found.sum()} of them")
    cat = kept.reset_index()
cat = cat[columns].sort_values(["room_type", "slot", "price_usd"])
assert not cat.duplicated(["room_type", "item_id"]).any()
cat.to_csv(CATALOG, index=False)

print(f"\nSaved {len(cat)} rows ({cat['item_id'].nunique()} unique items) to datasets/catalog.csv\n")
print(cat.groupby("room_type").agg(items=("item_id", "count"), slots=("slot", "nunique"),
                                   median_usd=("price_usd", "median")).to_string())
print("\nStyles per room:")
print(pd.crosstab(cat["room_type"], cat["style_tag"]).to_string())
