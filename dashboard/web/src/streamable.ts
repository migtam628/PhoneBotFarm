import type { Phone } from "./api";

/** A phone the live wall may stream: ready and not too warm (the server leaves warm and hot phones off the wall). */
export function canStream(p: Pick<Phone, "state" | "temp_level">): boolean {
  return p.state === "device" && p.temp_level !== "warm" && p.temp_level !== "hot";
}
