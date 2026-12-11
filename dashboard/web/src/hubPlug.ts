/** When three or more phones drop off at once it is almost always the USB hub, not the phones. The cure is
 * to cut the hub's power for a few seconds, which the smart plug can do. */
export function bannerFor(offline: number, plugConfigured: boolean): string | null {
  if (offline < 3) return null;
  return plugConfigured
    ? `${offline} phones are offline at once. That usually means the USB hub lost them: power cycle the hub with the smart plug.`
    : `${offline} phones are offline at once. That usually means the USB hub lost them. Add the smart plug in Settings to power cycle the hub from here.`;
}
