import type { CatalogItem, LayoutResult, PlacedItem } from "./types";

const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n));
const pyRound = (n: number) => {
  const f = Math.floor(n);
  return n - f === 0.5 ? (f % 2 === 0 ? f : f + 1) : Math.round(n);
};
const UTIL_BAND: [number, number] = [0.25, 0.45];

export type AddResult = { ok: true; item: PlacedItem } | { ok: false; reason: string };
function occupancy(layout: LayoutResult, items: PlacedItem[]) {
  const { rows, cols } = layout.room;
  const grid = Array.from({ length: rows }, () => new Array<number>(cols).fill(0));
  for (const p of items) for (let r = p.x; r < p.x + p.w; r++) for (let c = p.y; c < p.y + p.h; c++) if (grid[r]?.[c] !== undefined) grid[r][c] = 1;
  return grid;
}

const doorCells = (layout: LayoutResult): [number, number][] => {
  const { rows, cols } = layout.room;
  return [
    [rows - 1, Math.floor(cols / 2)],
    [rows - 2, Math.floor(cols / 2)],
  ];
};

export function placeItem(layout: LayoutResult, items: PlacedItem[], cat: CatalogItem): AddResult {
  const spend = items.reduce((s, p) => s + p.price_usd, 0);
  if (spend + cat.price_usd > layout.budget_usd) {
    const over = spend + cat.price_usd - layout.budget_usd;
    return { ok: false, reason: `${cat.name} would put you $${Math.ceil(over)} over budget.` };
  }
  const { rows, cols, cell_cm } = layout.room;
  const maxCells = Math.max(1, Math.floor(Math.min(rows, cols) / 2));
  const grid = occupancy(layout, items);
  const door = doorCells(layout);
  const w0 = clamp(pyRound(cat.depth_cm / cell_cm), 1, maxCells);
  const h0 = clamp(pyRound(cat.width_cm / cell_cm), 1, maxCells);

  const legal = (x: number, y: number, w: number, h: number) => {
    if (x + w > rows || y + h > cols) return false;
    for (let r = x; r < x + w; r++) for (let c = y; c < y + h; c++) if (grid[r][c]) return false;
    return !door.some(([r, c]) => r >= x && r < x + w && c >= y && c < y + h);
  };

  for (const rotated of [false, true]) {
    const [w, h] = rotated ? [h0, w0] : [w0, h0];
    const spots: [number, number][] = [];
    for (let x = 0; x <= rows - w; x++) for (let y = 0; y <= cols - h; y++) spots.push([x, y]);
    const wall = (x: number, y: number) => Math.min(x, y, rows - (x + w), cols - (y + h));
    spots.sort((a, b) => wall(a[0], a[1]) - wall(b[0], b[1]) || a[0] - b[0] || a[1] - b[1]);
    for (const [x, y] of spots) {
      if (legal(x, y, w, h)) {
        return {
          ok: true,
          item: {
            item_id: cat.item_id,
            name: cat.name,
            category: cat.category,
            x, y, w, h, rotated,
            price_usd: cat.price_usd,
            style: cat.style,
            height_cm: cat.height_cm,
            image_url: cat.image_url ?? null,
            model_url: cat.model_url ?? null,
          },
        };
      }
    }
  }
  return { ok: false, reason: `There is no free spot left for ${cat.name}. Remove a piece first.` };
}

function walkFraction(layout: LayoutResult, grid: number[][]) {
  const { rows, cols } = layout.room;
  let total = 0;
  for (const row of grid) for (const v of row) if (v === 0) total++;
  if (total === 0) return 0;
  const [dr, dc] = doorCells(layout)[0];
  if (grid[dr][dc] !== 0) return 0;
  const seen = new Set<number>([dr * cols + dc]);
  const q: [number, number][] = [[dr, dc]];
  for (let i = 0; i < q.length; i++) {
    const [r, c] = q[i];
    for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const nr = r + a, nc = c + b;
      if (nr >= 0 && nr < rows && nc >= 0 && nc < cols && grid[nr][nc] === 0 && !seen.has(nr * cols + nc)) {
        seen.add(nr * cols + nc);
        q.push([nr, nc]);
      }
    }
  }
  return seen.size / total;
}

export function rescore(layout: LayoutResult, items: PlacedItem[]): Pick<LayoutResult, "spend_usd" | "scores" | "metrics"> {
  const grid = occupancy(layout, items);
  const cells = layout.room.rows * layout.room.cols;
  const util = grid.flat().reduce((s, v) => s + v, 0) / cells;
  const walk = walkFraction(layout, grid);
  const spend = items.reduce((s, p) => s + p.price_usd, 0);
  const sim = items.length ? items.reduce((s, p) => s + (p.style === layout.theme ? 1 : 0.1 / 0.7), 0) / items.length : 0;
  const [lo, hi] = UTIL_BAND;
  const band = util >= lo && util <= hi ? 1 : Math.max(0, 1 - (util < lo ? lo - util : util - hi) / 0.25);
  const over = Math.max(0, spend - layout.budget_usd) / layout.budget_usd;
  return {
    spend_usd: spend,
    scores: {
      layout: Math.round(100 * (0.6 * walk + 0.4 * band)),
      style: Math.round(100 * sim),
      budget: Math.round(100 * Math.max(0, 1 - 3 * over)),
    },
    metrics: { utilization: util, walkway_connectivity: walk, style_similarity: sim, collision_rate: 0 },
  };
}