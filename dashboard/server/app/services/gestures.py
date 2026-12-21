"""Gestures: a swipe, a tap, a pinch... as a fixed list of finger steps.

A gesture is a plan, and the plan is the same every time: the same places, the same number of steps, the
same pauses. Places are fractions of the picture (0 to 1), so one plan fits every phone whatever its size.
The stream session plays a plan through its control socket (stream.py), on the main phone and on each
phone that is ticked, and the wall plays it on the phones it names.

Nothing here knows about phones or sockets: it is the data, so a test can read it and the page can match it."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Gesture:
    label: str          # what the page and the report call it
    hint: str           # one plain line for the button's tooltip


@dataclass(frozen=True)
class Step:
    delay: float        # seconds to wait before this step
    finger: int         # 0, or 1 for the second finger of a pinch
    action: str         # down | move | up
    x: float
    y: float


GESTURES: dict[str, Gesture] = {
    "swipe-up": Gesture("Swipe up", "Drag a finger up the screen: a feed scrolls on to what comes next"),
    "swipe-down": Gesture("Swipe down", "Drag a finger down the screen: back up the page, or pull to refresh"),
    "swipe-left": Gesture("Swipe left", "Drag a finger across to the left: the next page or card"),
    "swipe-right": Gesture("Swipe right", "Drag a finger across to the right: the page or card before"),
    "tap": Gesture("Tap", "Touch the middle of the screen once"),
    "double-tap": Gesture("Double tap", "Touch the middle of the screen twice, quickly"),
    "long-press": Gesture("Long press", "Hold a finger on the middle of the screen"),
    "pinch-in": Gesture("Pinch in", "Two fingers move together: zoom out"),
    "pinch-out": Gesture("Pinch out", "Two fingers move apart: zoom in"),
}

DRAG_STEPS = 8          # moves in a drag, evenly spaced
DRAG_SECONDS = 0.24     # how long a drag takes from first touch to last
TAP_SECONDS = 0.05      # a finger stays down this long for a tap
TAP_GAP_SECONDS = 0.1   # the pause between the two taps of a double tap
HOLD_SECONDS = 0.7      # Android treats a press as long after half a second

MID = 0.5
SWIPE_FROM, SWIPE_TO = 0.75, 0.25      # a vertical swipe covers the middle half of the screen, bottom to top
SIDE_FROM, SIDE_TO = 0.8, 0.2          # a sideways swipe stays clear of the edges, which are Back gestures
PINCH_NEAR, PINCH_FAR = 0.05, 0.3      # how far each finger is from the middle, closest and widest


def _drag(fingers: list[tuple[float, float, float, float]]) -> list[Step]:
    """Every finger goes down together, moves in DRAG_STEPS even steps, and comes up together."""
    out = [Step(0.0, i, "down", x, y) for i, (x, y, _, _) in enumerate(fingers)]
    gap = DRAG_SECONDS / DRAG_STEPS
    for n in range(1, DRAG_STEPS + 1):
        t = n / DRAG_STEPS
        for i, (x0, y0, x1, y1) in enumerate(fingers):
            out.append(Step(gap if i == 0 else 0.0, i, "move", x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    out += [Step(0.0, i, "up", x, y) for i, (_, _, x, y) in enumerate(fingers)]
    return out


def _press(hold: float) -> list[Step]:
    return [Step(0.0, 0, "down", MID, MID), Step(hold, 0, "up", MID, MID)]


def plan(name: str) -> list[Step]:
    """The steps of a gesture. Raises KeyError for a name that isn't one."""
    if name not in GESTURES:
        raise KeyError(name)
    if name == "swipe-up":
        return _drag([(MID, SWIPE_FROM, MID, SWIPE_TO)])
    if name == "swipe-down":
        return _drag([(MID, SWIPE_TO, MID, SWIPE_FROM)])
    if name == "swipe-left":
        return _drag([(SIDE_FROM, MID, SIDE_TO, MID)])
    if name == "swipe-right":
        return _drag([(SIDE_TO, MID, SIDE_FROM, MID)])
    if name == "tap":
        return _press(TAP_SECONDS)
    if name == "double-tap":
        return _press(TAP_SECONDS) + [Step(TAP_GAP_SECONDS, 0, "down", MID, MID), Step(TAP_SECONDS, 0, "up", MID, MID)]
    if name == "long-press":
        return _press(HOLD_SECONDS)
    near, far = MID - PINCH_NEAR, MID - PINCH_FAR
    if name == "pinch-out":
        return _drag([(near, MID, far, MID), (1 - near, MID, 1 - far, MID)])
    return _drag([(far, MID, near, MID), (1 - far, MID, 1 - near, MID)])           # pinch-in
