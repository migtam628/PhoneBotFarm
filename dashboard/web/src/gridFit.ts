/** How to lay out `n` phone screens in a box so that they are as big as they can be without scrolling. */
export interface GridFit {
  cols: number;
  rows: number;
  /** Width and height of one picture, in whole pixels. The height keeps the phone's shape. */
  tileWidth: number;
  tileHeight: number;
  /** True when even the best fit would be narrower than `minTile`: tiles stay `minTile` wide and the box scrolls. */
  scroll: boolean;
}

const NOTHING: GridFit = { cols: 0, rows: 0, tileWidth: 0, tileHeight: 0, scroll: false };

/** Try every number of columns and keep the one that gives the widest tile. `aspect` is width / height of a phone
 * (9 / 19.5 by default); `gap` is the space between tiles. A box that has not been measured (0 wide or tall)
 * and no phones both give nothing to draw. */
export function fitGrid(
  n: number,
  width: number,
  height: number,
  opts: { aspect?: number; gap?: number; minTile?: number } = {},
): GridFit {
  const { aspect = 9 / 19.5, gap = 8, minTile = 72 } = opts;
  if (n <= 0 || width <= 0 || height <= 0) return NOTHING;
  let best: { cols: number; rows: number; w: number } | null = null;
  for (let cols = 1; cols <= n; cols++) {
    const rows = Math.ceil(n / cols);
    const byWidth = (width - gap * (cols - 1)) / cols;
    const byHeight = ((height - gap * (rows - 1)) / rows) * aspect;
    const w = Math.floor(Math.min(byWidth, byHeight));
    if (!best || w > best.w) best = { cols, rows, w };
  }
  if (best && best.w >= minTile) {
    return { cols: best.cols, rows: best.rows, tileWidth: best.w, tileHeight: Math.round(best.w / aspect), scroll: false };
  }
  const cols = Math.max(1, Math.min(n, Math.floor((width + gap) / (minTile + gap))));
  return { cols, rows: Math.ceil(n / cols), tileWidth: minTile, tileHeight: Math.round(minTile / aspect), scroll: true };
}
