import { containedRect, onPicture, toFraction } from "../screenMath.ts";
import type { Box } from "../screenMath.ts";

/** Browsers number pointers however they like (a mouse is 1, fingers get large ids); the phone has ten
 * finger slots, 0 to 9, and the server takes the slot as the `id` of a touch message. */
export class PointerSlots {
  private held = new Map<number, number>(); // browser pointer id -> slot

  /** The slot for this pointer: the one it already has, else the lowest free one, else null (ten are down). */
  slot(browserId: number): number | null {
    const have = this.held.get(browserId);
    if (have !== undefined) return have;
    const used = new Set(this.held.values());
    for (let n = 0; n < 10; n++) {
      if (!used.has(n)) {
        this.held.set(browserId, n);
        return n;
      }
    }
    return null;
  }

  release(browserId: number): void {
    this.held.delete(browserId);
  }
}

/** Where a click on the canvas lands on the phone's picture, as 0..1 fractions, or null if it is in the
 * black bars around a picture whose shape differs from the canvas (or the picture has no size yet). The
 * picture is drawn contained, so the video's own width and height decide where it sits. */
export function pictureFraction(
  clientX: number,
  clientY: number,
  canvasRect: Box,
  videoW: number,
  videoH: number,
): { x: number; y: number } | null {
  if (!videoW || !videoH) return null;
  const f = toFraction(containedRect(canvasRect, videoW, videoH), clientX, clientY);
  return onPicture(f) ? f : null;
}
