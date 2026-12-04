/** Geometry for the remote screen. The screenshot is drawn with `object-contain`, so when
 * its shape differs from the box (a landscape app, an unusual screen) it is letterboxed.
 * Taps must be measured against the picture itself, not the whole box. */

export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** Where a picture of natural size nw x nh lands inside `box` with object-fit: contain. */
export function containedRect(box: Box, nw: number, nh: number): Box {
  if (!nw || !nh) return box;
  const scale = Math.min(box.width / nw, box.height / nh);
  const width = nw * scale;
  const height = nh * scale;
  return {
    left: box.left + (box.width - width) / 2,
    top: box.top + (box.height - height) / 2,
    width,
    height,
  };
}

/** A pointer position as 0..1 fractions of the picture. Values outside 0..1 are off the picture. */
export function toFraction(
  pic: Box,
  clientX: number,
  clientY: number,
): { x: number; y: number } {
  return {
    x: (clientX - pic.left) / pic.width,
    y: (clientY - pic.top) / pic.height,
  };
}

export const onPicture = (f: { x: number; y: number }) =>
  f.x >= 0 && f.x <= 1 && f.y >= 0 && f.y <= 1;

export const clamp01 = (f: { x: number; y: number }) => ({
  x: Math.min(1, Math.max(0, f.x)),
  y: Math.min(1, Math.max(0, f.y)),
});
