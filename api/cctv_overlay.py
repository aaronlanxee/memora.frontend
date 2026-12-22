"""
Memora CCTV window overlay.

Draws the OpenCV preview window in the same look as the Flutter app
(lib/theme.dart, dark theme): teal + warm yellow on a deep teal-black
surface, rounded cards and chips, Atkinson Hyperlegible text.

    header   logo + "Memora", LIVE / source / fps chips, clock
    boxes    rounded outline + soft tint, pill label with name and IDs
    footer   colour legend, object counts, "Press Q to close"

Shapes are drawn with OpenCV (anti-aliased). Text is drawn with Pillow
in one pass per frame so the app font can be used; without Pillow or
the font files it falls back to OpenCV's Hershey font.
"""

import os
import time
from datetime import datetime
from functools import lru_cache

import cv2
import numpy as np

from .object_colors import hex_to_bgr

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - Pillow is optional
    Image = ImageDraw = ImageFont = None


# ============================================================
# DESIGN TOKENS (mirrors lib/theme.dart, dark theme)
# Colours are BGR because OpenCV frames are BGR.
# ============================================================

def _hex(value):
    value = value.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return (b, g, r)


SURFACE = _hex("#0E1716")
SURFACE_HIGH = _hex("#1E2C2B")
ON_SURFACE = _hex("#E3EFED")
MUTED = _hex("#A9BDBA")
OUTLINE_VARIANT = _hex("#2A3A38")

PRIMARY = _hex("#5ED3C7")          # teal (dark theme primary)
ON_PRIMARY = _hex("#00332F")
SECONDARY = _hex("#F9DF77")        # warm yellow
ON_SECONDARY = _hex("#0D2926")     # ink

DANGER = _hex("#FF8A80")
DANGER_CONTAINER = _hex("#3A1614")

# Boxes use each registered object's own colour (object_colors.py).
# The tracker status is shown by the outline: solid = detected by YOLOE,
# dashed = followed by CSRT between detections.
STATUS_LABEL = {"YOLO": "Detected", "CSRT": "Tracking"}

BOX_DASH = 10
BOX_GAP = 7

HEADER_H = 60
FOOTER_H = 44
PAD = 16
PANEL_ALPHA = 0.84
BOX_TINT_ALPHA = 0.10
BOX_RADIUS = 12
BOX_THICKNESS = 2

FONT_DIR = os.path.join(os.path.dirname(__file__), "assets", "fonts")
FONT_FILES = {
    False: "AtkinsonHyperlegible-Regular.ttf",
    True: "AtkinsonHyperlegible-Bold.ttf",
}


# ============================================================
# TEXT (Pillow when available, Hershey fallback)
# ============================================================

@lru_cache(maxsize=32)
def _font(size, bold):

    if ImageFont is None:
        return None

    path = os.path.join(FONT_DIR, FONT_FILES[bold])

    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return None


@lru_cache(maxsize=1024)
def _text_width(text, size, bold):
    return int(round(_font(size, bold).getlength(text)))


@lru_cache(maxsize=1024)
def _text_mask(text, size, bold, anchor):
    """
    Rasterise text once and cache it as an alpha mask (float32, 0..1)
    plus its offset from the anchor point. Most labels repeat every
    frame, so rendering the font each frame would waste ~1 ms per label.
    """

    font = _font(size, bold)

    left, top, right, bottom = font.getbbox(text, anchor=anchor)

    w = max(1, right - left)
    h = max(1, bottom - top)

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text(
        (-left, -top), text, font=font, fill=255, anchor=anchor
    )

    alpha = np.asarray(mask, dtype=np.float32)[..., None] / 255.0

    return alpha, left, top


def _blit_text(img, x, y, text, size, color, bold, anchor):

    alpha, left, top = _text_mask(text, size, bold, anchor)

    x0 = int(x) + left
    y0 = int(y) + top
    h, w = alpha.shape[:2]

    # Clip to the frame
    ih, iw = img.shape[:2]

    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(iw, x0 + w), min(ih, y0 + h)

    if cx1 <= cx0 or cy1 <= cy0:
        return

    a = alpha[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    roi = img[cy0:cy1, cx0:cx1]

    blended = roi * (1.0 - a) + np.asarray(color, np.float32) * a

    roi[:] = blended.astype(np.uint8)


def _hershey_scale(size):
    return size / 30.0


def _hershey_thickness(bold):
    return 2 if bold else 1


class TextLayer:
    """
    Collects text for one frame and draws it all at once.
    anchor: "lm" (left-middle), "mm" (centre) or "rm" (right-middle).
    """

    def __init__(self):
        self.items = []
        self.use_pil = _font(16, False) is not None

    def width(self, text, size, bold=False):

        if self.use_pil:
            return _text_width(text, size, bold)

        (w, _), _ = cv2.getTextSize(
            text,
            cv2.FONT_HERSHEY_SIMPLEX,
            _hershey_scale(size),
            _hershey_thickness(bold)
        )

        return w

    def add(self, x, y, text, size, color, bold=False, anchor="lm"):
        self.items.append((x, y, text, size, color, bold, anchor))

    def draw(self, img):

        if not self.items:
            return

        if self.use_pil:

            for x, y, text, size, color, bold, anchor in self.items:
                _blit_text(img, x, y, text, size, color, bold, anchor)

        else:

            for x, y, text, size, color, bold, anchor in self.items:

                scale = _hershey_scale(size)
                thick = _hershey_thickness(bold)

                (w, h), _ = cv2.getTextSize(
                    text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick
                )

                if anchor == "mm":
                    x -= w // 2
                elif anchor == "rm":
                    x -= w

                cv2.putText(
                    img,
                    text,
                    (int(x), int(y + h // 2)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    scale,
                    color,
                    thick,
                    cv2.LINE_AA
                )

        self.items.clear()


# ============================================================
# SHAPES
# ============================================================

def _clip(img, x1, y1, x2, y2):

    h, w = img.shape[:2]

    return (
        max(0, int(x1)), max(0, int(y1)),
        min(w - 1, int(x2)), min(h - 1, int(y2))
    )


def blend_rect(img, x1, y1, x2, y2, color, alpha):
    """Translucent plain rectangle (panels)."""

    x1, y1, x2, y2 = _clip(img, x1, y1, x2, y2)

    if x2 <= x1 or y2 <= y1:
        return

    roi = img[y1:y2, x1:x2]
    solid = np.empty_like(roi)
    solid[:] = color

    cv2.addWeighted(solid, alpha, roi, 1.0 - alpha, 0, dst=roi)


def rounded_rect(img, x1, y1, x2, y2, radius, color, thickness=-1):
    """Anti-aliased rounded rectangle, filled when thickness < 0."""

    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)

    r = int(max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2)))

    corners = (
        ((x1 + r, y1 + r), 180),   # top-left
        ((x2 - r, y1 + r), 270),   # top-right
        ((x2 - r, y2 - r), 0),     # bottom-right
        ((x1 + r, y2 - r), 90),    # bottom-left
    )

    if thickness < 0:

        cv2.rectangle(img, (x1 + r, y1), (x2 - r, y2), color, -1)
        cv2.rectangle(img, (x1, y1 + r), (x2, y2 - r), color, -1)

        for center, _ in corners:
            cv2.circle(img, center, r, color, -1, cv2.LINE_AA)

        return

    lt = cv2.LINE_AA

    cv2.line(img, (x1 + r, y1), (x2 - r, y1), color, thickness, lt)
    cv2.line(img, (x1 + r, y2), (x2 - r, y2), color, thickness, lt)
    cv2.line(img, (x1, y1 + r), (x1, y2 - r), color, thickness, lt)
    cv2.line(img, (x2, y1 + r), (x2, y2 - r), color, thickness, lt)

    if r > 0:
        for center, angle in corners:
            cv2.ellipse(img, center, (r, r), angle, 0, 90, color, thickness, lt)


def _dashed_line(img, p1, p2, color, thickness, dash=BOX_DASH, gap=BOX_GAP):

    (x1, y1), (x2, y2) = p1, p2

    length = max(abs(x2 - x1), abs(y2 - y1))

    if length <= 0:
        return

    pos = 0

    while pos < length:

        end = min(pos + dash, length)

        a = (x1 + (x2 - x1) * pos // length, y1 + (y2 - y1) * pos // length)
        b = (x1 + (x2 - x1) * end // length, y1 + (y2 - y1) * end // length)

        cv2.line(img, a, b, color, thickness, cv2.LINE_AA)

        pos += dash + gap


def dashed_rounded_rect(img, x1, y1, x2, y2, radius, color, thickness):
    """Rounded outline with solid corners and dashed straight edges."""

    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)

    r = int(max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2)))

    _dashed_line(img, (x1 + r, y1), (x2 - r, y1), color, thickness)
    _dashed_line(img, (x1 + r, y2), (x2 - r, y2), color, thickness)
    _dashed_line(img, (x1, y1 + r), (x1, y2 - r), color, thickness)
    _dashed_line(img, (x2, y1 + r), (x2, y2 - r), color, thickness)

    if r > 0:
        for center, angle in (
            ((x1 + r, y1 + r), 180),
            ((x2 - r, y1 + r), 270),
            ((x2 - r, y2 - r), 0),
            ((x1 + r, y2 - r), 90),
        ):
            cv2.ellipse(
                img, center, (r, r), angle, 0, 90,
                color, thickness, cv2.LINE_AA
            )


def on_color(bgr):
    """Dark ink or white text, whichever reads better on bgr."""

    b, g, r = bgr
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b

    return ON_SECONDARY if luminance > 140 else (255, 255, 255)


def blend_rounded_rect(img, x1, y1, x2, y2, radius, color, alpha):
    """Translucent filled rounded rectangle (box tint, chips)."""

    cx1, cy1, cx2, cy2 = _clip(img, x1, y1, x2, y2)

    if cx2 <= cx1 or cy2 <= cy1:
        return

    roi = img[cy1:cy2 + 1, cx1:cx2 + 1]
    overlay = roi.copy()

    rounded_rect(
        overlay,
        x1 - cx1, y1 - cy1, x2 - cx1, y2 - cy1,
        radius, color, -1
    )

    cv2.addWeighted(overlay, alpha, roi, 1.0 - alpha, 0, dst=roi)


def chip(img, text_layer, x_right, cy, text, size=13, bold=False,
         fill=SURFACE_HIGH, text_color=ON_SURFACE, border=OUTLINE_VARIANT,
         dot=None):
    """
    Pill chip whose RIGHT edge is at x_right. Returns its left edge.
    """

    h = 30
    pad_x = 12
    dot_space = 14 if dot is not None else 0

    w = text_layer.width(text, size, bold) + pad_x * 2 + dot_space

    x1 = x_right - w
    y1 = cy - h // 2
    y2 = y1 + h

    rounded_rect(img, x1, y1, x_right, y2, h // 2, fill, -1)

    if border is not None:
        rounded_rect(img, x1, y1, x_right, y2, h // 2, border, 1)

    tx = x1 + pad_x

    if dot is not None:
        cv2.circle(img, (tx + 4, cy), 4, dot, -1, cv2.LINE_AA)
        tx += dot_space

    text_layer.add(tx, cy, text, size, text_color, bold)

    return x1


# ============================================================
# OVERLAY
# ============================================================

class CctvOverlay:
    """
    Renders the styled window on a display-size frame.

        overlay = CctvOverlay(FRAME_WIDTH, FRAME_HEIGHT)
        overlay.render(display_frame, tracker.boxes, source)

    boxes: list of dicts with bbox (frame coordinates), name,
    object_id, yolo_id and status ("YOLO" or "CSRT").
    """

    def __init__(self, frame_width, frame_height):

        self.frame_width = float(frame_width)
        self.frame_height = float(frame_height)

        self.text = TextLayer()

        self._last_time = None
        self._fps = 0.0

    # --------------------------------------------------------

    def _tick(self):

        now = time.perf_counter()

        if self._last_time is not None:

            dt = now - self._last_time

            if dt > 0:
                instant = 1.0 / dt
                self._fps = (
                    instant if self._fps == 0
                    else self._fps * 0.9 + instant * 0.1
                )

        self._last_time = now

    def render(self, img, boxes, source):

        self._tick()

        self._draw_boxes(img, boxes)
        self._draw_header(img, source)
        self._draw_footer(img, boxes)

        self.text.draw(img)

        return img

    # --------------------------------------------------------
    # HEADER
    # --------------------------------------------------------

    def _draw_header(self, img, source):

        t = self.text
        w = img.shape[1]
        cy = HEADER_H // 2

        blend_rect(img, 0, 0, w, HEADER_H, SURFACE, PANEL_ALPHA)
        cv2.line(img, (0, HEADER_H), (w, HEADER_H), OUTLINE_VARIANT, 1)

        # Logo mark + wordmark
        logo = 36
        lx, ly = PAD, cy - logo // 2

        rounded_rect(img, lx, ly, lx + logo, ly + logo, 10, PRIMARY, -1)
        t.add(lx + logo // 2, cy, "M", 22, ON_PRIMARY, bold=True, anchor="mm")

        tx = lx + logo + 12
        t.add(tx, cy - 9, "Memora", 20, ON_SURFACE, bold=True)
        t.add(tx, cy + 12, "Live camera view", 13, MUTED)

        # Clock (right)
        now = datetime.now()
        clock = now.strftime("%I:%M:%S %p").lstrip("0")
        date = now.strftime("%a, %b %d")

        right = w - PAD

        t.add(right, cy - 9, clock, 17, ON_SURFACE, bold=True, anchor="rm")
        t.add(right, cy + 12, date, 13, MUTED, anchor="rm")

        clock_w = max(t.width(clock, 17, True), t.width(date, 13))

        # Chips, right to left
        x = right - clock_w - 20

        x = chip(img, t, x, cy, f"{self._fps:.0f} fps")

        source_label = {
            "RTSP": "CCTV camera",
            "WEBCAM": "Webcam",
        }.get(str(source).upper(), str(source))

        x = chip(img, t, x - 8, cy, source_label)

        chip(
            img, t, x - 8, cy, "LIVE",
            bold=True,
            fill=DANGER_CONTAINER,
            text_color=DANGER,
            border=None,
            dot=DANGER
        )

    # --------------------------------------------------------
    # FOOTER
    # --------------------------------------------------------

    def _draw_footer(self, img, boxes):

        t = self.text
        h, w = img.shape[:2]
        top = h - FOOTER_H
        cy = top + FOOTER_H // 2

        blend_rect(img, 0, top, w, h, SURFACE, PANEL_ALPHA)
        cv2.line(img, (0, top), (w, top), OUTLINE_VARIANT, 1)

        # Legend: solid line = detected, dashed line = tracking
        x = PAD

        for status in ("YOLO", "CSRT"):

            label = STATUS_LABEL[status]

            if status == "YOLO":
                cv2.line(img, (x, cy), (x + 22, cy), ON_SURFACE, 2, cv2.LINE_AA)
            else:
                _dashed_line(img, (x, cy), (x + 22, cy), ON_SURFACE, 2,
                             dash=6, gap=4)

            t.add(x + 30, cy, label, 14, ON_SURFACE)

            x += 30 + t.width(label, 14) + 20

        # Divider
        cv2.line(img, (x, cy - 10), (x, cy + 10), OUTLINE_VARIANT, 1)
        x += 20

        # Counts
        detected = sum(1 for b in boxes if b["status"] == "YOLO")
        tracking = len(boxes) - detected

        if boxes:
            noun = "object" if len(boxes) == 1 else "objects"
            summary = (
                f"{len(boxes)} {noun} in view  ·  "
                f"{detected} detected  ·  {tracking} tracking"
            )
        else:
            summary = "Watching for your objects…"

        t.add(x, cy, summary, 14, MUTED)

        # "Press [Q] to close" (right)
        right = w - PAD

        t.add(right, cy, "to close", 14, MUTED, anchor="rm")
        right -= t.width("to close", 14) + 8

        key = 24
        kx1 = right - key
        ky1 = cy - key // 2

        rounded_rect(img, kx1, ky1, right, ky1 + key, 6, SURFACE_HIGH, -1)
        rounded_rect(img, kx1, ky1, right, ky1 + key, 6, MUTED, 1)
        t.add(kx1 + key // 2, cy, "Q", 14, ON_SURFACE, bold=True, anchor="mm")

        t.add(kx1 - 8, cy, "Press", 14, MUTED, anchor="rm")

    # --------------------------------------------------------
    # BOXES
    # --------------------------------------------------------

    def _draw_boxes(self, img, boxes):

        t = self.text
        h, w = img.shape[:2]

        sx = w / self.frame_width
        sy = h / self.frame_height

        for box in boxes:

            color = hex_to_bgr(box.get("color"))
            text_color = on_color(color)
            tracking = box["status"] == "CSRT"

            fx1, fy1, fx2, fy2 = box["bbox"]

            x1, y1 = int(fx1 * sx), int(fy1 * sy)
            x2, y2 = int(fx2 * sx), int(fy2 * sy)

            if x2 - x1 < 4 or y2 - y1 < 4:
                continue

            # Soft tint + rounded outline
            blend_rounded_rect(
                img, x1, y1, x2, y2, BOX_RADIUS, color, BOX_TINT_ALPHA
            )
            outline = dashed_rounded_rect if tracking else rounded_rect
            outline(img, x1, y1, x2, y2, BOX_RADIUS, color, BOX_THICKNESS)

            # Pill label: bold name + IDs
            name = str(box["name"])
            name = name[:1].upper() + name[1:]

            yolo_id = box["yolo_id"]
            meta = (
                f"ID {box['object_id']}  ·  "
                f"YOLO {yolo_id if yolo_id is not None else '--'}"
            )

            name_w = t.width(name, 15, True)
            meta_w = t.width(meta, 12)

            pill_h = 28
            pill_w = 12 + name_w + 10 + meta_w + 12

            px1 = min(max(x1, 4), w - pill_w - 4)

            # Above the box; inside it when that would hit the header
            py1 = y1 - pill_h - 6

            if py1 < HEADER_H + 6:
                py1 = max(y1, HEADER_H) + 6

            py2 = py1 + pill_h
            pcy = py1 + pill_h // 2

            rounded_rect(img, px1, py1, px1 + pill_w, py2, 12, color, -1)

            t.add(px1 + 12, pcy, name, 15, text_color, bold=True)
            t.add(px1 + 12 + name_w + 10, pcy, meta, 12, text_color)
