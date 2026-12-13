/** Where each phone sits in the grid of the other phones beside the open one (the full-screen Focus). Opening a phone
 * from the grid gives its slot to the phone that was open, so every other tile stays where it was and the one you
 * left is where your eye just was. The order lives for the visit; a new visit starts in the list's own order. */
export interface Slots {
  /** Every phone, in the order the grid shows them; the open phone's own entry is skipped when drawing. */
  order: string[];
  /** The phone that is open now. */
  current: string;
}

const same = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

/** Brings the order up to date with the phones that exist and the phone that is open. Gives back `state` itself
 * when nothing changed, so it is safe to call while drawing. */
export function reconcileSlots(state: Slots | null, serials: string[], current: string): Slots {
  const known = new Set(serials);
  let order = state ? state.order.filter((s) => known.has(s)) : [];
  const have = new Set(order);
  order = order.concat(serials.filter((s) => !have.has(s)));
  if (state && state.current !== current) {
    const from = order.indexOf(state.current);
    const to = order.indexOf(current);
    if (from >= 0 && to >= 0) {
      order = order.slice();
      [order[from], order[to]] = [order[to], order[from]];
    }
  }
  if (state && state.current === current && same(state.order, order)) return state;
  return { order, current };
}

/** The phones for the grid: the ones in the list that are not open, in slot order. */
export function othersIn(state: Slots, serials: string[]): string[] {
  const known = new Set(serials);
  return state.order.filter((s) => s !== state.current && known.has(s));
}
