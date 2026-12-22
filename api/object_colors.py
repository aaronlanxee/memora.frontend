"""
Bounding-box colours for registered objects.

Each registered object gets a colour automatically when it is saved
(RegisteredObjects.save). The CCTV window draws that object's box in
it, and the app shows it beside the name on the "My items" card.

Pure module (no Django imports) so migrations can use it too.
"""

from collections import Counter

# Bright, clearly different colours that read well on live video and
# carry dark text (the CCTV label pills). Order = order they are given out.
PALETTE = [
    "#5ED3C7",  # teal (Memora primary)
    "#F9DF77",  # warm yellow
    "#FF8A80",  # coral
    "#7CB8FF",  # sky blue
    "#B9A3FF",  # lavender
    "#A6E36B",  # lime
    "#FFB74D",  # orange
    "#F48FB1",  # pink
    "#4DD0E1",  # cyan
    "#FFAB91",  # peach
    "#81C784",  # green
    "#E6EE9C",  # pale lime
]

DEFAULT_COLOR = PALETTE[0]


def normalise_name(name):
    return " ".join(str(name or "").lower().split())


def choose_color(name, siblings):
    """
    Colour for a new object of one user.

    siblings: (name, color) of that user's other registered objects.

    - Another photo of an item the user already has (same name) keeps
      that item's colour.
    - Otherwise the first palette colour the user isn't using yet;
      when all are used, the least-used one.
    """

    wanted = normalise_name(name)

    used = Counter()

    for other_name, color in siblings:

        if not color:
            continue

        if wanted and normalise_name(other_name) == wanted:
            return color

        used[color.upper()] += 1

    return min(PALETTE, key=lambda c: (used[c.upper()], PALETTE.index(c)))


def hex_to_bgr(value, fallback=DEFAULT_COLOR):
    """'#RRGGBB' -> (B, G, R) for OpenCV."""

    for candidate in (value, fallback):

        text = str(candidate or "").strip().lstrip("#")

        if len(text) == 6:
            try:
                r, g, b = (int(text[i:i + 2], 16) for i in (0, 2, 4))
                return (b, g, r)
            except ValueError:
                pass

    return (199, 211, 94)
