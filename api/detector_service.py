import os
import cv2
import json
import re
import time
import threading
import traceback
from datetime import datetime

import numpy as np
import torch
from transformers import AutoModel
from ultralytics import YOLOE

from .cctv_overlay import CctvOverlay



# ============================================================
# CONFIGURATION
# ============================================================

# CCTV RTSP URL
RTSP_URL = "rtsp://axxzron:aaron12345@192.168.108.158:554/stream1"

YOLO_MODEL_PATH = "yoloe-26x-seg.pt"

# CCTV resolution
FRAME_WIDTH = 1280
FRAME_HEIGHT = 720

# Display resolution
DISPLAY_WIDTH = 960
DISPLAY_HEIGHT = 540

# YOLOE settings
IMG_SIZE = 416
CONFIDENCE = 0.30
IOU = 0.50

# Filled from RegisteredObjects at runtime: the names USERS gave their
# objects (normalised), e.g. ["mug", "red bag"]
TARGET_CLASSES = []
model_version = 0

# registered name -> the word YOLOE is actually asked to look for,
# e.g. {"mug": "cup", "red bag": "backpack"}. Filled at runtime.
DETECTOR_PROMPTS = {}

# The distinct words given to the live YOLOE model (DETECTOR_PROMPTS values)
ACTIVE_PROMPTS = []

# ------------------------------------------------------------
# DETECTOR PROMPTS
# YOLOE finds an object much more reliably with the word it learned it
# under ("cup", "bottle", "backpack") than with the user's own word
# ("mug", "tumbler", "bag"). Each registered name is therefore mapped
# to the best detector word; boxes and answers still show the user's
# own name.
#
# How the word is chosen for a registered name (first that works):
#   1. PROMPT_ALIASES (whole name, then its last word, e.g. "red mug"
#      -> "mug" -> "cup")
#   2. the name / its last word if it is already a well-known word
#      (PROMPT_VOCABULARY)
#   3. the closest PROMPT_VOCABULARY word according to YOLOE's own
#      text encoder, if it is very close (PROMPT_AUTO_MIN_SIMILARITY)
#   4. the user's own word
# ...and a word is only used if it actually finds the object in the
# user's registered photo (PROMPT_VERIFY_CONFIDENCE). Otherwise the next
# candidate is tried.
# ------------------------------------------------------------

# User word -> better detector words, best first. Add your own here.
PROMPT_ALIASES = {
    # cups / drinks
    "mug": ["cup"], "coffee mug": ["cup"], "tea cup": ["cup"],
    "teacup": ["cup"], "drinking glass": ["cup"],
    "cup": ["cap"],
    "tumbler": ["bottle", "cup"], "tumblr": ["bottle", "cup"],
    "flask": ["bottle"],
    "thermos": ["bottle"], "water bottle": ["bottle"],
    "jug": ["bottle"], "canteen": ["bottle"],
    # bags
    "bag": ["backpack", "handbag"], "school bag": ["backpack"],
    "schoolbag": ["backpack"], "rucksack": ["backpack"],
    "knapsack": ["backpack"], "sling bag": ["backpack", "handbag"],
    "purse": ["handbag"], "tote": ["handbag"], "tote bag": ["handbag"],
    "shoulder bag": ["handbag"], "luggage": ["suitcase"],
    "trolley bag": ["suitcase"],
    # phones / electronics
    "phone": ["cell phone"], "cellphone": ["cell phone"],
    "mobile": ["cell phone"], "mobile phone": ["cell phone"],
    "smartphone": ["cell phone"], "iphone": ["cell phone"],
    "remote control": ["remote"], "tv remote": ["remote"],
    "aircon remote": ["remote"], "controller": ["remote"],
    "computer": ["laptop"], "macbook": ["laptop"],
    # personal items
    "spectacles": ["glasses"], "eyeglasses": ["glasses"],
    "shades": ["sunglasses"], "keys": ["key"], "car keys": ["key"],
    "keychain": ["key"], "wristwatch": ["watch"], "cap": ["hat"],
    "shoes": ["shoe"], "sneakers": ["shoe"], "sandals": ["shoe"],
    "slippers": ["shoe"], "medicine": ["bottle", "box"],
    "pills": ["bottle"], "vitamins": ["bottle"],
    "magazine": ["book"], "scissor": ["scissors"],
    # Tagalog
    "baso": ["cup"], "tasa": ["cup"], "bote": ["bottle"],
    "payong": ["umbrella"], "susi": ["key"], "salamin": ["glasses"],
    "sapatos": ["shoe"], "tsinelas": ["shoe"], "pitaka": ["wallet"],
    "selpon": ["cell phone"], "relo": ["watch"], "sumbrero": ["hat"],
    "libro": ["book"], "gunting": ["scissors"], "suklay": ["comb"],
}

# Well-known words for small household objects that YOLOE detects
# reliably (mostly COCO / LVIS names). Used for step 2 and 3 above.
PROMPT_VOCABULARY = [
    "backpack", "handbag", "suitcase", "umbrella", "bottle", "cup",
    "wine glass", "bowl", "plate", "fork", "knife", "spoon",
    "cell phone", "remote", "laptop", "keyboard", "mouse", "book",
    "clock", "vase", "scissors", "teddy bear", "toothbrush", "tie",
    "sports ball", "wallet", "key", "glasses", "sunglasses", "watch",
    "hat", "shoe", "towel", "pillow", "box", "basket", "toy", "pen",
    "headphones", "helmet", "glove", "belt", "comb", "lamp", "camera",
    "tablet", "charger", "flashlight",
]

# Step 3: how close (0..1, YOLOE text-encoder cosine) a vocabulary word
# must be to the user's name to be tried (e.g. "rucksack" -> "backpack"
# 0.95, "spectacles" -> "glasses" 0.93; "flask" -> "bottle" 0.73 is not
# close enough, so "flask" relies on PROMPT_ALIASES instead).
PROMPT_AUTO_MIN_SIMILARITY = 0.80

# A detector word is accepted for a name only if it finds the object in
# the user's registered photo with at least this confidence.
PROMPT_VERIFY_CONFIDENCE = 0.25

# At most this many registered photos per name are used for the check
PROMPT_VERIFY_MAX_PHOTOS = 3

# Photo check results and text-encoder neighbours are remembered here,
# so each photo is only checked once (also across restarts)
PROMPT_CACHE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "detector_prompts.json"
)

# How often (seconds) to check RegisteredObjects for new or removed names
CLASS_REFRESH_SECONDS = 1

# A detection cycle starts when at least this many NEW video frames have
# arrived since the previous one started. Detection runs in a background
# thread, so the video window never waits for it.
DETECTION_INTERVAL = 10
MAX_CSRT_ESTIMATIONS = 3

# CPU threads PyTorch may use. Half the cores are left free for the video
# window, the CSRT tracker and the stream reader, so they stay smooth
# while the models run. Raise it if detection feels too slow, lower it
# if the window still stutters (None = PyTorch's default).
TORCH_THREADS = max(1, (os.cpu_count() or 2) // 2)

# Folder for the most recent YOLO frame of each currently missing object
LAST_SEEN_DIR = "last_seen"

# ------------------------------------------------------------
# VIDEO SOURCE FALLBACK
# If the CCTV RTSP stream can't be reached (e.g. no Wi-Fi),
# Memora switches to the local webcam and keeps checking
# whether the CCTV has come back.
# ------------------------------------------------------------

# Webcam device index (0 = default camera)
WEBCAM_INDEX = int(os.getenv("MEMORA_WEBCAM_INDEX", "0"))

# RTSP connection attempts before falling back to the webcam
RTSP_CONNECT_ATTEMPTS = 3

# How long each RTSP connection attempt may take (milliseconds)
RTSP_OPEN_TIMEOUT_MS = 5000

# While on the webcam, try RTSP again every this many seconds
RTSP_RETRY_INTERVAL = 30

# ------------------------------------------------------------
# RE-IDENTIFICATION SETTINGS
# Used only when ByteTrack hands out an ID Memora hasn't seen
# for that class. Best-effort matching, NOT guaranteed identity.
# ------------------------------------------------------------

# Appearance matters most; overlap is only a small bonus, because an
# object that was moved has no overlap with where it used to be.
WEIGHT_IOU = 0.15
WEIGHT_APPEARANCE = 0.85

# A candidate must reach this appearance similarity (0..1)
MIN_APPEARANCE_SIMILARITY = 0.60

# ...and this combined score to be accepted as the same object
MIN_MATCH_SCORE = 0.50

# ByteTrack only looks at box overlap and motion, so it can give the same
# ID to two DIFFERENT objects (e.g. one cup is removed and another is put
# in the same spot). A ByteTrack ID match for an object that was NOT
# continuously visible is therefore only trusted if the detection also
# looks like the object it would be matched to.
BYTETRACK_VERIFY_SIMILARITY = 0.55

# ...but if the object was seen in the previous detection cycle and is
# still in (almost) the same place (IoU at least this), it is the same
# physical object even if a hand or a new angle changed how it looks.
BYTETRACK_TRUST_IOU = 0.50

# An object that is currently being tracked is still visible where its
# box is, so it can't also be the new object that appeared elsewhere.
# A tracked object can only be re-matched to a detection overlapping it
# by at least this much (IoU). Objects that are lost have no such limit.
MIN_IOU_FOR_TRACKED_OBJECT = 0.30

# If the best candidate isn't at least this much better than the
# runner-up, the match is ambiguous (e.g. two similar-looking cups) and a
# NEW object is created instead of guessing.
MATCH_MARGIN = 0.05

# Appearance model: DINOv2 embeddings (Hugging Face transformers).
# "facebook/dinov2-small" is light enough for CPU; use
# "facebook/dinov2-base" for better accuracy on a GPU.
EMBEDDING_MODEL = "facebook/dinov2-small"

# Crops are padded to a square and resized to this (multiple of 14)
EMBEDDING_INPUT_SIZE = 224

# ------------------------------------------------------------
# APPEARANCE COMPARISON
# Two crops are compared with three complementary scores (each 0..1):
#
#   global  DINOv2 CLS token + mask-weighted patch average: the overall
#           look and shape of the object. Averaged with a mirrored copy
#           of the crop, so it is less sensitive to which way it faces.
#   local   DINOv2 patch-to-patch matching: every part of one crop looks
#           for its most similar part anywhere in the other crop (and
#           back). Catches fine details (prints, logos, stickers,
#           texture) that make YOUR cup different from another cup, and
#           still works when the object is rotated, moved or partly
#           covered by a hand.
#   colour  saturation-aware HSV histogram of the object pixels only.
#           Grey/white/black pixels have no reliable hue, so they go to
#           separate brightness bins instead of random hue bins, and
#           hue bins are "soft" so a small white-balance shift between
#           cameras doesn't jump bins.
#
#   similarity = W_GLOBAL * global + W_LOCAL * local + W_COLOR * colour
# (weights are normalised, so they don't have to add up to 1; on a
# greyscale / night-IR frame the colour part is left out automatically)
#
# Tuned on Memora CCTV frames (registered red backpack vs. a grey one,
# with simulated hand occlusion, mirroring, lighting change, JPEG and
# night IR): the gap between "same object" and "different object"
# scores grew from 3.13 to 4.18 (sum over all tests) compared with the
# previous DINOv2 0.85 + HSV 0.15 vector.
# ------------------------------------------------------------
W_GLOBAL = 0.40
W_LOCAL = 0.20
W_COLOR = 0.40

# Local matching: patch tokens are pooled to a LOCAL_GRID x LOCAL_GRID grid
# of object parts; a cell needs at least LOCAL_MIN_COVERAGE of it on the
# object (mask) to count, and at most LOCAL_MAX_TOKENS parts are kept.
LOCAL_GRID = 8
LOCAL_MIN_COVERAGE = 0.35
LOCAL_MAX_TOKENS = 40

# Only the best-matching fraction of parts counts, so parts hidden by a
# hand (or seen only from one side) don't drag the score down.
LOCAL_KEEP_FRACTION = 0.70

# Colour histogram: chromatic pixels -> hue x saturation bins,
# low-saturation / dark pixels -> brightness (grey level) bins.
COLOR_HUE_BINS = 18
COLOR_SAT_BINS = 2
COLOR_GRAY_BINS = 4
COLOR_MIN_SATURATION = 45   # 0..255; below this a pixel counts as grey
COLOR_MIN_VALUE = 40        # 0..255; below this a pixel counts as black

# Live frames are white-balanced (grey-world over the whole frame) before
# the crop is described, so a lighting change (daylight vs warm lamp)
# doesn't change the object's colours. Gains are limited to this range.
WHITE_BALANCE_LIVE = True
WHITE_BALANCE_LIMITS = (0.75, 1.33)

# A frame this colourless (mean channel spread, 0..255) is a greyscale /
# night-IR frame: its colours say nothing, so the colour part is left
# out of the comparison instead of counting as "different colour".
GRAYSCALE_FRAME_SPREAD = 6.0

# Average each live crop's global vector with its mirror image. Doubles
# the DINOv2 work per detection, so it is on by default only with a GPU.
# Registered photos are always embedded with the mirror copy.
FLIP_TTA_LIVE = torch.cuda.is_available()

# Use the YOLOE segmentation mask to remove the background from a crop.
# A mask covering less than this fraction of its box is ignored.
MASK_MIN_COVERAGE = 0.15

# A view is only stored in an object's gallery (its long-term memory of
# how it looks) if YOLOE was fairly sure of it and the object isn't cut
# off by the frame edge. Poor views are still used for matching; they
# just aren't remembered, so they can't teach Memora a wrong look.
GALLERY_MIN_CONFIDENCE = 0.35
GALLERY_BORDER_MARGIN = 3   # pixels

# Each object keeps a gallery of its most DIFFERENT recent views and is
# compared against the closest one (handles different viewing angles).
APPEARANCE_GALLERY_SIZE = 12

# A new view this dissimilar to every stored view is probably a bad crop
# (a hand, a wrong box) and is not added to the gallery...
GALLERY_MIN_SIMILARITY = 0.40

# ...unless it happens this many times in a row (then the stored views
# were the bad ones, so the new look replaces them).
GALLERY_MAX_REJECTS = 5

# A new view this similar to a stored one just refreshes that stored view
GALLERY_DUPLICATE_SIMILARITY = 0.90

# Print IoU / appearance scores for every candidate pair (for tuning)
DEBUG_REID = False

# Ignore crops smaller than this (pixels): too blurry to embed
MIN_CROP_SIZE = 24

# ------------------------------------------------------------
# REGISTERED OBJECT MATCHING
# A live or last-seen object only counts as the user's registered
# object if its appearance is at least this similar (0..1)
# to the photo they registered. Starting guess: tune with DEBUG_REID.
# ------------------------------------------------------------
REGISTERED_MATCH_THRESHOLD = 0.65

# A registered object is compared with the NEWEST views of a tracked
# object (this many detection cycles), not with everything it has ever
# looked like. Otherwise, if a different object replaces yours under the
# same track, the old views would still match your photo.
RECENT_VIEWS = 3

# Several registered objects can look alike (two cups). A tracked object
# is credited to the registered object it looks MOST like:
#  - at query time, it is ignored for a registered object if another
#    registered object of the same class matches it better by more than
#    this margin
#  - when a last-seen record is saved, the best registered object must
#    beat the runner-up by at least this margin, otherwise the match is
#    too close to call and nothing is saved
REGISTERED_MARGIN = 0.03

# Confidence used to find the object inside a registered photo
REFERENCE_CONFIDENCE = 0.25

# A registered photo is also embedded as small, blurry, JPEG-compressed
# copies (object's longest side in pixels) to look like tiny CCTV crops,
# and the vectors are averaged.
REFERENCE_SIM_SIZES = (64, 112)

# JPEG quality used for those copies (CCTV streams are heavily compressed)
REFERENCE_SIM_JPEG_QUALITY = 60

# Extra margin kept around the object when it is cropped out of the
# registered photo (fraction of the box size)
REFERENCE_CROP_PADDING = 0.08

# ------------------------------------------------------------
# BYTETRACK CONFIG
# memora_bytetrack.yaml (next to this file) uses a shorter ID memory
# than the default. Falls back to Ultralytics' default if missing.
# ------------------------------------------------------------
_MEMORA_TRACKER_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "memora_bytetrack.yaml"
)

if os.path.exists(_MEMORA_TRACKER_PATH):
    TRACKER_CONFIG = _MEMORA_TRACKER_PATH
else:
    TRACKER_CONFIG = "bytetrack.yaml"
    print(
        "[TRACKER] memora_bytetrack.yaml not found next to the detector; "
        "using the default bytetrack.yaml."
    )


# ============================================================
# OPENCV CONFIGURATION
# ============================================================

os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
    "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay"
)

cv2.setNumThreads(1)


# ============================================================
# SHARED STATE
# ============================================================

service_started = False
service_starting = False

service_lock = threading.Lock()

yolo_model = None
embedder = None
stream = None

# Second YOLOE copy used only to crop registered photos, so it never
# interferes with the tracking model running in the detector thread.
reference_detector = None
reference_lock = threading.Lock()

# Called (in a worker thread) whenever an object is saved as "last seen"
last_seen_callback = None

# Snapshot of the latest tracking state, published by the detector
# loop once per frame and read by submit_query() from other threads.
state_lock = threading.Lock()

shared_state = {
    "frame": None,      # latest clean (un-annotated) frame
    "source": None,     # "RTSP" or "WEBCAM"
    "objects": []       # light copies of every tracked object
}


# ============================================================
# RTSP STREAM READER
# ============================================================

class VideoSourceReader:
    """
    Reads frames from the CCTV RTSP stream. If RTSP is unavailable,
    falls back to the local webcam and periodically retries RTSP.
    The active source name ("RTSP" or "WEBCAM") is in self.source.
    """

    def __init__(self, url, webcam_index):

        self.url = url
        self.webcam_index = webcam_index
        self.latest_frame = None
        self.source = None

        # Counts published frames, so readers can tell a NEW frame
        # from the one they already have
        self.frame_id = 0

        self.lock = threading.Lock()
        self.running = False
        self.thread = None

    def start(self):

        self.running = True

        self.thread = threading.Thread(
            target=self._update,
            daemon=True,
            name="MemoraVideoReader"
        )

        self.thread.start()

        return self

    # --------------------------------------------------------
    # OPEN HELPERS
    # --------------------------------------------------------

    def _open_rtsp(self, attempts):

        for attempt in range(1, attempts + 1):

            if not self.running:
                return None

            try:
                cap = cv2.VideoCapture(
                    self.url,
                    cv2.CAP_FFMPEG,
                    [
                        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                        RTSP_OPEN_TIMEOUT_MS,
                        cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                        RTSP_OPEN_TIMEOUT_MS
                    ]
                )
            except TypeError:
                # Older OpenCV without the params argument
                cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)

            if cap.isOpened():

                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

                return cap

            cap.release()

            print(
                f"Unable to connect to CCTV "
                f"(attempt {attempt}/{attempts})."
            )

            time.sleep(1)

        return None

    def _open_webcam(self):

        cap = cv2.VideoCapture(self.webcam_index)

        if not cap.isOpened():

            cap.release()

            return None

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        return cap

    def _publish(self, frame, source):

        # Every consumer (window, CSRT, YOLOE) gets the same size
        if frame.shape[1] != FRAME_WIDTH or frame.shape[0] != FRAME_HEIGHT:

            frame = cv2.resize(frame, (FRAME_WIDTH, FRAME_HEIGHT))

        with self.lock:

            self.latest_frame = frame
            self.source = source
            self.frame_id += 1

    # --------------------------------------------------------
    # READ LOOPS
    # --------------------------------------------------------

    def _read_rtsp_until_failure(self, cap):

        while self.running:

            ret, frame = cap.read()

            if not ret:

                print("CCTV stream interrupted.")

                return

            self._publish(frame, "RTSP")

    def _read_webcam_until_rtsp_returns(self, cap):
        """
        Read the webcam. Every RTSP_RETRY_INTERVAL seconds, probe
        the CCTV. Returns an open RTSP capture if it came back,
        or None if the webcam failed first.
        """

        last_probe = time.time()

        while self.running:

            ret, frame = cap.read()

            if not ret:

                print("Webcam stream interrupted.")

                return None

            self._publish(frame, "WEBCAM")

            if time.time() - last_probe >= RTSP_RETRY_INTERVAL:

                last_probe = time.time()

                rtsp_cap = self._open_rtsp(1)

                if rtsp_cap is not None:

                    print("CCTV is back. Switching from webcam to RTSP.")

                    return rtsp_cap

        return None

    # --------------------------------------------------------
    # MAIN THREAD
    # --------------------------------------------------------

    def _update(self):

        rtsp_cap = None

        while self.running:

            if rtsp_cap is None:

                rtsp_cap = self._open_rtsp(RTSP_CONNECT_ATTEMPTS)

            # ---------- CCTV available ----------
            if rtsp_cap is not None:

                print("RTSP connected!")

                self._read_rtsp_until_failure(rtsp_cap)

                rtsp_cap.release()

                rtsp_cap = None

                time.sleep(1)

                continue

            # ---------- CCTV unavailable: use webcam ----------
            print("CCTV unavailable. Falling back to webcam...")

            webcam = self._open_webcam()

            if webcam is None:

                print("Webcam unavailable too. Retrying...")

                time.sleep(2)

                continue

            print(f"Webcam connected (index {self.webcam_index}).")

            rtsp_cap = self._read_webcam_until_rtsp_returns(webcam)

            webcam.release()

    def read(self):

        with self.lock:

            if self.latest_frame is None:
                return None

            return self.latest_frame.copy()

    def peek(self):
        """
        Like read_with_info(), but WITHOUT copying the frame:
            (frame, frame_id, "RTSP" / "WEBCAM")
        frame is None if nothing has arrived yet.

        The frame is shared, so it is READ-ONLY: never draw on it or
        modify it (resize or copy first). A new frame is a new array, so
        a frame you hold stays valid.
        """

        with self.lock:

            return self.latest_frame, self.frame_id, self.source

    def read_with_info(self):
        """
        Newest frame together with its frame number and the source
        it came from, read at the same moment:
            (frame copy, frame_id, "RTSP" / "WEBCAM")
        frame is None if nothing has arrived yet.
        """

        with self.lock:

            if self.latest_frame is None:
                return None, self.frame_id, self.source

            return (
                self.latest_frame.copy(),
                self.frame_id,
                self.source
            )

    def stop(self):

        self.running = False

        if self.thread:

            self.thread.join(timeout=2)


# ============================================================
# CSRT TRACKER
# ============================================================

def ensure_csrt_available():
    """Raise early if OpenCV has no CSRT tracker."""

    if hasattr(cv2, "TrackerCSRT_create"):
        return

    if hasattr(cv2, "legacy") and hasattr(
        cv2.legacy,
        "TrackerCSRT_create"
    ):
        return

    raise RuntimeError(
        "CSRT unavailable. Install opencv-contrib-python."
    )


def create_csrt_tracker(frame, bbox):

    x1, y1, x2, y2 = map(int, bbox)

    width = x2 - x1
    height = y2 - y1

    if width <= 0 or height <= 0:
        return None

    if hasattr(cv2, "TrackerCSRT_create"):

        tracker = cv2.TrackerCSRT_create()

    elif hasattr(cv2, "legacy") and hasattr(
        cv2.legacy,
        "TrackerCSRT_create"
    ):

        tracker = cv2.legacy.TrackerCSRT_create()

    else:

        raise RuntimeError(
            "CSRT unavailable. Install opencv-contrib-python."
        )

    tracker.init(frame, (x1, y1, width, height))

    return tracker


# ============================================================
# MODEL + CLASS NAME HELPERS
# ============================================================

def load_yoloe(names, embeddings=None):
    """
    Load YOLOE and set custom text prompt classes (optionally with
    precomputed text embeddings, which skips the text encoder).
    """

    model = YOLOE(YOLO_MODEL_PATH)

    model.set_classes(list(names), embeddings)

    return model


def apply_target_classes(names, prompts_by_name):
    """
    Switch to a new set of registered names. The YOLOE model is only
    rebuilt (in the background, detection keeps running) when the set of
    detector WORDS changes; a new name that maps to a word already in
    use only updates the name mapping.
    """

    global yolo_model, TARGET_CLASSES, DETECTOR_PROMPTS
    global ACTIVE_PROMPTS, model_version

    prompts = sorted(set(prompts_by_name.values()))

    # Names first, so labels of the new model's detections resolve
    TARGET_CLASSES = list(names)
    DETECTOR_PROMPTS = dict(prompts_by_name)

    if prompts != ACTIVE_PROMPTS or (yolo_model is None) != (not prompts):

        yolo_model = load_yoloe(prompts) if prompts else None
        ACTIVE_PROMPTS = prompts
        model_version += 1

    mapping = ", ".join(
        name if prompt == name else f"{name} -> {prompt}"
        for name, prompt in sorted(DETECTOR_PROMPTS.items())
    )

    print(f"[CLASSES] Now detecting: {mapping or 'nothing'}")


def normalise_name(name):
    """The registered name, lowercased with extra spaces removed."""
    return " ".join(str(name).lower().split())


def registered_photos():
    """
    Every registered name (from all users) with the file paths of its
    registered photos: {normalised name: [path, ...]}.
    """
    from django.db import close_old_connections
    from django.core.files.storage import default_storage
    from .models import RegisteredObjects

    close_old_connections()

    photos = {}

    for name, image in RegisteredObjects.objects.values_list("name", "image"):

        name = normalise_name(name)

        if not name:
            continue

        paths = photos.setdefault(name, [])

        if not image:
            continue

        try:
            path = default_storage.path(image)
        except Exception:
            continue

        if path not in paths:
            paths.append(path)

    return photos


def registered_names():
    """Every name in RegisteredObjects, from all users."""

    return sorted(registered_photos())


# normalised registered name -> (id of the first object registered with
# that name, its box colour "#RRGGBB"). Filled by refresh_target_classes.
NAME_COLORS = {}


def load_name_colors():

    global NAME_COLORS

    from .models import RegisteredObjects

    colors = {}

    for obj_id, name, color in (
        RegisteredObjects.objects
        .order_by("id")
        .values_list("id", "name", "color")
    ):
        name = normalise_name(name)

        if name and color and name not in colors:
            colors[name] = (obj_id, color)

    NAME_COLORS = colors


def get_class_color(class_id):
    """
    Box colour for a tracked detector class. Several registered names
    can share one detector word ("mug", "tea cup" -> "cup"); the box
    then uses the colour of the one registered first.
    """

    class_id = str(class_id)

    entries = [
        NAME_COLORS[name]
        for name, prompt in DETECTOR_PROMPTS.items()
        if prompt == class_id and name in NAME_COLORS
    ]

    return min(entries)[1] if entries else None


def refresh_target_classes():
    """
    Reload YOLOE only if the registered names, or the detector word
    chosen for one of them, have changed.
    """

    try:
        photos = registered_photos()

        load_name_colors()

        names = sorted(photos)

        if yolo_model is None and not names:
            return

        prompts_by_name = {
            name: choose_prompt(name, photos[name])
            for name in names
        }

        if (
            names != TARGET_CLASSES
            or prompts_by_name != DETECTOR_PROMPTS
        ):
            apply_target_classes(names, prompts_by_name)

    except Exception:
        print("[CLASSES] Could not load registered names; will retry.")
        traceback.print_exc()


def watch_registered_names(stopped):

    while not stopped.wait(CLASS_REFRESH_SECONDS):
        refresh_target_classes()


def get_class_name(class_id):
    """
    The name(s) USERS gave to a detector class, for labels:
    "cup" -> "mug" (or "mug / tea cup" if several names share "cup").
    """

    class_id = str(class_id)

    names = [
        name for name, prompt in DETECTOR_PROMPTS.items()
        if prompt == class_id
    ]

    return " / ".join(sorted(names)) if names else class_id


# ============================================================
# DETECTOR PROMPT SELECTION
# ============================================================

_prompt_state_lock = threading.Lock()

# {"scores": {photo path: {"stamp": ..., "prompts": {word: confidence}}},
#  "neighbours": {name: [[vocabulary word, similarity], ...]}}
_prompt_state = None

# word -> YOLOE text embedding (1, 1, D) tensor
_text_embeddings = {}


def _load_prompt_state():

    global _prompt_state

    if _prompt_state is not None:
        return _prompt_state

    state = {"scores": {}, "neighbours": {}}

    try:
        with open(PROMPT_CACHE_FILE, "r", encoding="utf-8") as file:
            loaded = json.load(file)

        if isinstance(loaded, dict):
            state["scores"] = dict(loaded.get("scores") or {})
            state["neighbours"] = dict(loaded.get("neighbours") or {})

    except FileNotFoundError:
        pass

    except Exception as e:
        print(f"[PROMPTS] Could not read {PROMPT_CACHE_FILE}: {e}")

    _prompt_state = state

    return state


def _save_prompt_state():

    try:
        temp_path = PROMPT_CACHE_FILE + ".tmp"

        with open(temp_path, "w", encoding="utf-8") as file:
            json.dump(_prompt_state, file, indent=1, sort_keys=True)

        os.replace(temp_path, PROMPT_CACHE_FILE)

    except Exception as e:
        print(f"[PROMPTS] Could not save {PROMPT_CACHE_FILE}: {e}")


def _with_reference_detector(work):
    """
    Run work(model) with the reference YOLOE model (the copy used for
    registered photos, never the live one), loading it on first use.
    """

    global reference_detector, reference_classes

    with reference_lock:

        if reference_detector is None:
            reference_detector = load_yoloe(["object"])
            reference_classes = ["object"]

        return work(reference_detector)


def _text_embedding(model, word):
    """YOLOE text embedding of one word (cached). Call inside the lock."""

    embedding = _text_embeddings.get(word)

    if embedding is None:
        embedding = model.get_text_pe([word])
        _text_embeddings[word] = embedding

    return embedding


def _use_reference_prompt(model, word):
    """Point the reference model at one word. Call inside the lock."""

    global reference_classes

    if reference_classes != [word]:
        model.set_classes([word], _text_embedding(model, word))
        reference_classes = [word]


def _vocabulary_neighbours(name):
    """
    PROMPT_VOCABULARY words closest to the name according to YOLOE's
    own text encoder: [[word, similarity], ...], best first (cached).
    """

    state = _load_prompt_state()

    with _prompt_state_lock:
        cached = state["neighbours"].get(name)

    if cached is not None:
        return cached

    def work(model):

        vocabulary = _text_embeddings.get("__vocabulary__")

        if vocabulary is None:
            vocabulary = model.get_text_pe(PROMPT_VOCABULARY)[0]
            _text_embeddings["__vocabulary__"] = vocabulary

        query = model.get_text_pe([name])[0]

        normalize = torch.nn.functional.normalize

        similarity = (
            normalize(query, dim=-1) @ normalize(vocabulary, dim=-1).T
        )[0]

        top = similarity.topk(min(3, len(PROMPT_VOCABULARY)))

        return [
            [PROMPT_VOCABULARY[int(index)], round(float(score), 4)]
            for score, index in zip(top.values, top.indices)
        ]

    try:
        neighbours = _with_reference_detector(work)

    except Exception as e:
        print(f"[PROMPTS] Text-encoder lookup failed for '{name}': {e}")
        return []

    with _prompt_state_lock:
        state["neighbours"][name] = neighbours
        _save_prompt_state()

    return neighbours


def _singular(word):

    if word.endswith("es") and word[:-2] in PROMPT_VOCABULARY:
        return word[:-2]

    if word.endswith("s") and word[:-1] in PROMPT_VOCABULARY:
        return word[:-1]

    return word


def prompt_candidates(name, use_text_encoder=True):
    """
    Detector words to try for a registered name, best first. Always
    ends with the user's own word.
    """

    name = normalise_name(name)

    words = name.split()
    head = words[-1] if words else name

    candidates = []

    def add(word):
        if word and word not in candidates:
            candidates.append(word)

    # 1. known better words (whole name first, then its last word)
    for key in (name, head):
        for word in PROMPT_ALIASES.get(key, ()):
            add(word)

    # 2. already a well-known word ("cup", "red backpack" -> "backpack")
    for word in (name, head, _singular(head)):
        if word in PROMPT_VOCABULARY:
            add(word)

    # 3. YOLOE's text encoder says it is (almost) the same thing
    if use_text_encoder and not candidates:
        for word, similarity in _vocabulary_neighbours(name):
            if similarity >= PROMPT_AUTO_MIN_SIMILARITY:
                add(word)

    # 4. the user's own word
    add(name)

    return candidates


def _photo_key(path):
    """Changes when the photo file changes."""

    try:
        stat = os.stat(path)
    except OSError:
        return None

    return f"{stat.st_size}:{int(stat.st_mtime)}"


def _main_subject(model, image):
    """
    The registered object in a photo: of all detections the confident
    AND large one. Returns {"bbox", "polygon", "confidence",
    "class_id"} or None. Call inside the lock.
    """

    results = model.predict(
        image,
        conf=min(REFERENCE_CONFIDENCE, PROMPT_VERIFY_CONFIDENCE),
        verbose=False
    )

    height, width = image.shape[:2]

    best = None
    best_score = 0.0

    for result in results:

        boxes = result.boxes

        if boxes is None:
            continue

        polygons = (
            result.masks.xy
            if result.masks is not None
            else None
        )

        for i in range(len(boxes)):

            confidence = float(boxes.conf[i].item())

            bbox = tuple(
                float(value)
                for value in boxes.xyxy[i].cpu().numpy()
            )

            area = (
                max(0.0, bbox[2] - bbox[0])
                * max(0.0, bbox[3] - bbox[1])
                / float(width * height)
            )

            score = confidence * (area ** 0.5)

            if score <= best_score:
                continue

            polygon = None

            if (
                polygons is not None
                and i < len(polygons)
                and len(polygons[i]) >= 3
            ):
                polygon = polygons[i]

            best_score = score

            best = {
                "bbox": bbox,
                "polygon": polygon,
                "confidence": confidence,
                "class_id": result.names[int(boxes.cls[i].item())]
            }

    return best


def _photo_confidence(path, word):
    """
    How confidently YOLOE finds the registered object in the photo at
    path when asked for word (0 = not found, None = unreadable).
    Cached per photo file.
    """

    state = _load_prompt_state()

    key = _photo_key(path)

    if key is None:
        return None

    with _prompt_state_lock:

        entry = state["scores"].get(path)

        if entry is not None and entry.get("stamp") == key:

            cached = entry["prompts"].get(word)

            if cached is not None:
                return cached

    image = cv2.imread(path)

    if image is None:
        return None

    # Speed: a phone photo doesn't need full resolution for this
    longest = max(image.shape[:2])

    if longest > 960:
        scale = 960.0 / longest
        image = cv2.resize(
            image,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_AREA
        )

    def work(model):
        _use_reference_prompt(model, word)
        return _main_subject(model, image)

    detection = _with_reference_detector(work)

    confidence = 0.0 if detection is None else round(
        detection["confidence"], 4
    )

    with _prompt_state_lock:

        entry = state["scores"].get(path)

        if entry is None or entry.get("stamp") != key:
            entry = {"stamp": key, "prompts": {}}
            state["scores"][path] = entry

        entry["prompts"][word] = confidence

        _save_prompt_state()

    return confidence


def choose_prompt(name, photo_paths=()):
    """
    The detector word for a registered name: the first candidate (see
    prompt_candidates) that really finds the object in at least one of
    the user's registered photos. Without a usable photo, the first
    candidate. If no candidate passes, the one that came closest.
    """

    candidates = prompt_candidates(name)

    paths = list(photo_paths)[:PROMPT_VERIFY_MAX_PHOTOS]

    if not paths:
        return candidates[0]

    best_word = candidates[0]
    best_confidence = 0.0
    readable = False

    for word in candidates:

        confidences = [
            confidence
            for confidence in (
                _photo_confidence(path, word) for path in paths
            )
            if confidence is not None
        ]

        if not confidences:
            continue

        readable = True

        confidence = max(confidences)

        if confidence >= PROMPT_VERIFY_CONFIDENCE:

            if word != candidates[0]:
                print(
                    f"[PROMPTS] '{name}': '{candidates[0]}' didn't find "
                    f"it in the photo; using '{word}' "
                    f"({confidence:.2f})."
                )

            return word

        if confidence > best_confidence:
            best_word = word
            best_confidence = confidence

    if readable:
        print(
            f"[PROMPTS] '{name}': no word found it in the photo clearly; "
            f"using '{best_word}' ({best_confidence:.2f})."
        )

    return best_word


def detector_class(name):
    """
    The detector class (YOLOE word) for a registered name, e.g.
    "mug" -> "cup". Objects tracked by Memora carry this as class_id.
    """

    name = normalise_name(name)

    if not name:
        return None

    prompt = DETECTOR_PROMPTS.get(name)

    if prompt is not None:
        return prompt

    # Not resolved yet (just registered): best guess without photos
    return prompt_candidates(name, use_text_encoder=False)[0]


# ============================================================
# APPEARANCE + OVERLAP HELPERS
# ============================================================

class AppearanceEmbedder:
    """
    Turns an object crop into ONE flat float32 vector made of three parts:

        [ global (2*H) | colour (C) | local parts (LOCAL_MAX_TOKENS * H) ]

      global  L2-normalised [CLS token | mask-weighted patch average]
              of DINOv2 (optionally averaged with the mirrored crop)
      colour  square-rooted, saturation-aware HSV histogram (unit length,
              so a dot product = Bhattacharyya similarity)
      local   up to LOCAL_MAX_TOKENS L2-normalised DINOv2 part
              descriptors (rows of zeros = unused slots)

    The background is blanked with the YOLOE segmentation mask, so only
    the object itself is compared. Compare two vectors with
    appearance_similarity() / view_similarity(), NOT with a plain dot
    product.
    """

    PATCH = 14

    def __init__(self):

        self.device = "cuda" if torch.cuda.is_available() else "cpu"

        # embed() is called from the detector thread AND request threads
        self.lock = threading.Lock()

        self.model = AutoModel.from_pretrained(
            EMBEDDING_MODEL
        ).to(self.device).eval()

        self.mean = np.array(
            [0.485, 0.456, 0.406],
            dtype=np.float32
        )

        self.std = np.array(
            [0.229, 0.224, 0.225],
            dtype=np.float32
        )

        self.grid = EMBEDDING_INPUT_SIZE // self.PATCH

        self.hidden = int(self.model.config.hidden_size)

        # Layout of the vectors this embedder produces
        self.global_dim = 2 * self.hidden
        self.color_dim = COLOR_HUE_BINS * COLOR_SAT_BINS + COLOR_GRAY_BINS
        self.local_tokens = LOCAL_MAX_TOKENS
        self.local_dim = self.local_tokens * self.hidden

        self.dim = self.global_dim + self.color_dim + self.local_dim

        # ImageNet-mean colour (BGR): neutral for padding and for the
        # removed background
        self.fill = (104, 116, 124)

        print(
            f"Appearance model loaded: {EMBEDDING_MODEL} "
            f"on {self.device} (vector length {self.dim}: "
            f"global {self.global_dim}, colour {self.color_dim}, "
            f"local {self.local_tokens}x{self.hidden})"
        )

    # --------------------------------------------------------

    def _color_vector(self, crop, mask):
        """
        Saturation-aware colour histogram of the object pixels.

        Hue is only meaningful for coloured pixels, so:
          - coloured pixels  -> COLOR_HUE_BINS x COLOR_SAT_BINS bins
            (brightness ignored: robust to lighting changes)
          - grey/white/black -> COLOR_GRAY_BINS brightness bins
        Neighbouring bins share a little of each count ("soft" bins), so
        a small colour shift between cameras doesn't move a pixel into a
        completely different bin. Square-rooted, so the dot product of
        two vectors is the Bhattacharyya similarity.
        """

        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)

        hue = hsv[..., 0].astype(np.int32)
        sat = hsv[..., 1].astype(np.int32)
        val = hsv[..., 2].astype(np.int32)

        if mask is not None:
            pixels = mask > 0
        else:
            pixels = np.ones(hue.shape, dtype=bool)

        chromatic = (
            pixels
            & (sat >= COLOR_MIN_SATURATION)
            & (val >= COLOR_MIN_VALUE)
        )

        achromatic = pixels & ~chromatic

        # ---- coloured pixels: hue x saturation ----
        hue_bin = np.minimum(
            hue[chromatic] * COLOR_HUE_BINS // 180,
            COLOR_HUE_BINS - 1
        )

        sat_bin = np.minimum(
            (sat[chromatic] - COLOR_MIN_SATURATION) * COLOR_SAT_BINS
            // (256 - COLOR_MIN_SATURATION),
            COLOR_SAT_BINS - 1
        )

        chroma = np.bincount(
            hue_bin * COLOR_SAT_BINS + sat_bin,
            minlength=COLOR_HUE_BINS * COLOR_SAT_BINS
        ).astype(np.float32).reshape(COLOR_HUE_BINS, COLOR_SAT_BINS)

        # soft bins; hue is circular (red wraps around)
        chroma = (
            0.5 * chroma
            + 0.25 * np.roll(chroma, 1, axis=0)
            + 0.25 * np.roll(chroma, -1, axis=0)
        )

        # ---- grey pixels: brightness ----
        gray_bin = np.minimum(
            val[achromatic] * COLOR_GRAY_BINS // 256,
            COLOR_GRAY_BINS - 1
        )

        gray = np.bincount(
            gray_bin,
            minlength=COLOR_GRAY_BINS
        ).astype(np.float32)

        soft_gray = 0.6 * gray
        soft_gray[1:] += 0.2 * gray[:-1]
        soft_gray[:-1] += 0.2 * gray[1:]
        # keep the edge bins' share so the total stays the same
        soft_gray[0] += 0.2 * gray[0]
        soft_gray[-1] += 0.2 * gray[-1]

        hist = np.concatenate([chroma.ravel(), soft_gray])

        total = float(hist.sum())

        if total <= 0:

            hist = np.ones_like(hist)
            total = float(hist.sum())

        return np.sqrt(hist / total).astype(np.float32)

    @staticmethod
    def _frame_colour_info(frame):
        """
        Returns (grey-world gains per BGR channel, is_greyscale) for a
        whole frame, measured on a small copy.
        """

        small = cv2.resize(
            frame,
            (64, 36),
            interpolation=cv2.INTER_AREA
        ).reshape(-1, 3).astype(np.float32)

        spread = float(
            np.abs(small - small.mean(axis=1, keepdims=True)).mean()
        )

        if spread < GRAYSCALE_FRAME_SPREAD:
            return None, True

        # ignore near-black and blown-out pixels
        brightness = small.mean(axis=1)

        usable = small[(brightness > 20) & (brightness < 235)]

        if len(usable) < 50:
            return None, False

        means = usable.mean(axis=0) + 1e-6

        gains = np.clip(
            means.mean() / means,
            WHITE_BALANCE_LIMITS[0],
            WHITE_BALANCE_LIMITS[1]
        ).astype(np.float32)

        return gains, False

    def _prepare(self, frame, bbox, polygon, gains=None, no_colour=False):
        """
        Crop -> white-balance (gains) -> remove background (if a mask is
        available) -> pad to a square (so long objects like remotes
        aren't cut off or stretched) -> resize -> normalise.

        no_colour: the frame is greyscale (night IR), the colour part is
        left empty (zeros) so it is ignored when comparing.

        Returns (CHW array, patch weights, colour vector) or None.
        """

        height, width = frame.shape[:2]

        x1, y1, x2, y2 = map(int, bbox)

        x1 = max(0, min(x1, width - 1))
        y1 = max(0, min(y1, height - 1))
        x2 = max(0, min(x2, width))
        y2 = max(0, min(y2, height))

        if (x2 - x1) < MIN_CROP_SIZE or (y2 - y1) < MIN_CROP_SIZE:
            return None

        crop = frame[y1:y2, x1:x2].copy()

        if gains is not None:
            crop = np.clip(
                crop.astype(np.float32) * gains,
                0,
                255
            ).astype(np.uint8)

        crop_h, crop_w = crop.shape[:2]

        # ---- object mask from the YOLOE segmentation polygon ----
        mask = None
        color_mask = None

        if polygon is not None and len(polygon) >= 3:

            m = np.zeros((crop_h, crop_w), dtype=np.uint8)

            points = np.round(
                np.asarray(polygon, dtype=np.float32) - [x1, y1]
            ).astype(np.int32)

            cv2.fillPoly(m, [points], 255)

            if (m > 0).mean() >= MASK_MIN_COVERAGE:

                # small dilation so object edges aren't cut off (DINOv2
                # needs the outline)
                mask = cv2.dilate(m, np.ones((5, 5), np.uint8))

                # ...but the colour only uses pixels safely INSIDE the
                # object, so background around the edge doesn't leak in
                eroded = cv2.erode(m, np.ones((3, 3), np.uint8))

                color_mask = eroded if (eroded > 0).any() else m

        if no_colour:
            color = np.zeros(self.color_dim, dtype=np.float32)
        else:
            color = self._color_vector(crop, color_mask)

        if mask is not None:
            crop[mask == 0] = self.fill

        # ---- pad to a square ----
        side = max(crop_h, crop_w)

        canvas = np.full((side, side, 3), self.fill, dtype=np.uint8)

        weight = np.zeros((side, side), dtype=np.float32)

        offset_y = (side - crop_h) // 2
        offset_x = (side - crop_w) // 2

        canvas[
            offset_y:offset_y + crop_h,
            offset_x:offset_x + crop_w
        ] = crop

        # Patch weights: 1 on the object, 0 on padding / background
        weight[
            offset_y:offset_y + crop_h,
            offset_x:offset_x + crop_w
        ] = 1.0 if mask is None else (mask > 0).astype(np.float32)

        canvas = cv2.resize(
            canvas,
            (EMBEDDING_INPUT_SIZE, EMBEDDING_INPUT_SIZE),
            interpolation=cv2.INTER_AREA
        )

        weight = cv2.resize(
            weight,
            (self.grid, self.grid),
            interpolation=cv2.INTER_AREA
        )

        rgb = cv2.cvtColor(
            canvas,
            cv2.COLOR_BGR2RGB
        ).astype(np.float32) / 255.0

        rgb = (rgb - self.mean) / self.std

        return rgb.transpose(2, 0, 1), weight, color

    def _global_vectors(self, tokens, patch_weights):
        """[CLS | mask-weighted patch average], L2-normalised."""

        normalize = torch.nn.functional.normalize

        cls_token = normalize(tokens[:, 0], dim=1)

        patches = tokens[:, -self.grid * self.grid:]

        flat_weights = patch_weights.flatten(1) + 1e-6

        pooled = (
            patches * flat_weights.unsqueeze(-1)
        ).sum(dim=1) / flat_weights.sum(dim=1, keepdim=True)

        pooled = normalize(pooled, dim=1)

        return normalize(torch.cat([cls_token, pooled], dim=1), dim=1)

    def _local_vectors(self, tokens, patch_weights):
        """
        Object-part descriptors: patch tokens pooled (mask-weighted) to a
        LOCAL_GRID x LOCAL_GRID grid. Cells mostly off the object are
        dropped; the most-covered LOCAL_MAX_TOKENS cells are kept (in grid
        order). Returns (batch, LOCAL_MAX_TOKENS, H); unused rows are 0.
        """

        batch = tokens.shape[0]

        patches = tokens[:, -self.grid * self.grid:]

        patches = patches.transpose(1, 2).reshape(
            batch, self.hidden, self.grid, self.grid
        )

        weights = patch_weights.unsqueeze(1)

        pool = torch.nn.functional.adaptive_avg_pool2d

        cell_weight = pool(weights, LOCAL_GRID)

        cells = pool(patches * weights, LOCAL_GRID) / (cell_weight + 1e-6)

        cells = cells.flatten(2).transpose(1, 2)            # (B, G*G, H)
        cell_weight = cell_weight.flatten(1)                # (B, G*G)

        cells = torch.nn.functional.normalize(cells, dim=2).cpu().numpy()
        cell_weight = cell_weight.cpu().numpy()

        out = np.zeros(
            (batch, self.local_tokens, self.hidden),
            dtype=np.float32
        )

        for b in range(batch):

            valid = np.flatnonzero(cell_weight[b] >= LOCAL_MIN_COVERAGE)

            if valid.size > self.local_tokens:

                order = np.argsort(-cell_weight[b][valid], kind="stable")

                valid = np.sort(valid[order[:self.local_tokens]])

            out[b, :valid.size] = cells[b, valid]

        return out

    @torch.no_grad()
    def embed(
        self,
        frame,
        bboxes,
        polygons=None,
        flip=None,
        white_balance=None
    ):
        """
        Embed several crops in ONE forward pass.

        polygons: optional list aligned with bboxes holding each
        object's YOLOE mask polygon (frame coordinates) or None.

        flip: also embed the mirrored crops and average the global
        vectors (None = FLIP_TTA_LIVE).

        white_balance: grey-world white-balance the frame first (None =
        WHITE_BALANCE_LIVE). Only meaningful for a whole camera frame,
        NOT for an image that is mostly the object itself.

        Returns a list aligned with bboxes; unusable crops give None.
        """

        if polygons is None:
            polygons = [None] * len(bboxes)

        if flip is None:
            flip = FLIP_TTA_LIVE

        if white_balance is None:
            white_balance = WHITE_BALANCE_LIVE

        results = [None] * len(bboxes)

        if not len(bboxes):
            return results

        gains, greyscale = self._frame_colour_info(frame)

        if not white_balance:
            gains = None

        tensors = []
        weights = []
        colors = []
        indices = []

        for i, (bbox, polygon) in enumerate(zip(bboxes, polygons)):

            prepared = self._prepare(
                frame,
                bbox,
                polygon,
                gains=gains,
                no_colour=greyscale
            )

            if prepared is None:
                continue

            array, weight, color = prepared

            tensors.append(array)
            weights.append(weight)
            colors.append(color)
            indices.append(i)

        if not tensors:
            return results

        count = len(tensors)

        images = np.stack(tensors)
        patch_weights = np.stack(weights)

        if flip:
            # mirrored copies (width axis) in the same batch
            images = np.concatenate([images, images[..., ::-1]])
            patch_weights = np.concatenate(
                [patch_weights, patch_weights[..., ::-1]]
            )

        batch = torch.from_numpy(
            np.ascontiguousarray(images)
        ).to(self.device)

        patch_weights = torch.from_numpy(
            np.ascontiguousarray(patch_weights)
        ).to(self.device)

        with self.lock:

            tokens = self.model(pixel_values=batch).last_hidden_state

        global_vectors = self._global_vectors(tokens, patch_weights)

        if flip:
            global_vectors = torch.nn.functional.normalize(
                global_vectors[:count] + global_vectors[count:],
                dim=1
            )

        global_vectors = global_vectors.cpu().numpy()

        # Parts come from the original orientation only: the matching
        # already lets every part find its partner anywhere
        local_vectors = self._local_vectors(
            tokens[:count],
            patch_weights[:count]
        )

        for slot, index in enumerate(indices):

            results[index] = np.concatenate([
                global_vectors[slot],
                colors[slot],
                local_vectors[slot].ravel()
            ]).astype(np.float32)

        return results


def is_current_embedding(vector):
    """
    True if a stored registered-photo embedding was made by the current
    appearance model (same vector length). Older embeddings must be
    recomputed with compute_reference_embedding().
    """

    if vector is None or embedder is None:
        return False

    array = np.asarray(vector)

    # one vector, or a 2-D array holding several views of one object
    if array.ndim == 1:
        return array.shape[0] == embedder.dim

    if array.ndim == 2:
        return array.shape[0] > 0 and array.shape[1] == embedder.dim

    return False


def _split_views(views):
    """(n, dim) vectors -> global (n, G), colour (n, C), local (n, K, H)."""

    g_end = embedder.global_dim
    c_end = g_end + embedder.color_dim

    return (
        views[:, :g_end],
        views[:, g_end:c_end],
        views[:, c_end:].reshape(len(views), embedder.local_tokens, -1)
    )


def _similarity_matrix(views_a, views_b):
    """
    Compare every vector in views_a (na, dim) with every vector in
    views_b (nb, dim).

    Returns four (na, nb) arrays: total, global, local, colour.
    """

    global_a, color_a, local_a = _split_views(views_a)
    global_b, color_b, local_b = _split_views(views_b)

    global_score = global_a @ global_b.T

    color_score = color_a @ color_b.T

    # ---- local: symmetric best-partner ("chamfer") part matching ----
    na, tokens, hidden = local_a.shape
    nb = local_b.shape[0]

    valid_a = np.abs(local_a).sum(axis=2) > 0          # (na, K)
    valid_b = np.abs(local_b).sum(axis=2) > 0          # (nb, K)

    pair = (
        local_a.reshape(na * tokens, hidden)
        @ local_b.reshape(nb * tokens, hidden).T
    ).reshape(na, tokens, nb, tokens).transpose(0, 2, 1, 3)
    # pair[i, j, k, l] = part k of view i  vs  part l of view j

    # each part of A -> its best partner in B
    best_in_b = np.where(
        valid_b[None, :, None, :], pair, -1.0
    ).max(axis=3)                                       # (na, nb, K)

    # each part of B -> its best partner in A
    best_in_a = np.where(
        valid_a[:, None, :, None], pair, -1.0
    ).max(axis=2)                                       # (na, nb, K)

    count_a = valid_a.sum(axis=1)                       # (na,)
    count_b = valid_b.sum(axis=1)                       # (nb,)

    def trimmed_mean(best, valid, count):
        # mean of the best LOCAL_KEEP_FRACTION of each view's parts
        ranked = -np.sort(-np.where(valid, best, -np.inf), axis=2)
        keep = np.maximum(
            np.ceil(count * LOCAL_KEEP_FRACTION).astype(np.int64),
            1
        )
        used = np.arange(ranked.shape[2]) < keep[..., None]
        return (
            np.where(used, ranked, 0.0).sum(axis=2)
            / keep
        )

    a_to_b = trimmed_mean(
        best_in_b,
        np.broadcast_to(valid_a[:, None, :], best_in_b.shape),
        np.broadcast_to(count_a[:, None], best_in_b.shape[:2])
    )

    b_to_a = trimmed_mean(
        best_in_a,
        np.broadcast_to(valid_b[None, :, :], best_in_a.shape),
        np.broadcast_to(count_b[None, :], best_in_a.shape[:2])
    )

    local_score = 0.5 * (a_to_b + b_to_a)

    # No usable parts on one side (e.g. a tiny crop): use the global score
    no_parts = (count_a == 0)[:, None] | (count_b == 0)[None, :]

    local_score = np.where(no_parts, global_score, local_score)

    # No colour on one side (greyscale / night-IR frame): leave the colour
    # part out instead of counting it as "a different colour"
    has_colour = (
        (np.abs(color_a).sum(axis=1) > 0)[:, None]
        & (np.abs(color_b).sum(axis=1) > 0)[None, :]
    )

    colour_weight = np.where(has_colour, W_COLOR, 0.0)

    weight_sum = np.maximum(W_GLOBAL + W_LOCAL + colour_weight, 1e-6)

    total = (
        W_GLOBAL * global_score
        + W_LOCAL * local_score
        + colour_weight * color_score
    ) / weight_sum

    clip = lambda array: np.clip(array, 0.0, 1.0)

    return clip(total), clip(global_score), clip(local_score), clip(color_score)


def _as_views(embedding):
    """One vector or a 2-D array of views -> (n, dim) float32 array."""

    views = np.asarray(embedding, dtype=np.float32)

    if views.ndim == 1:
        views = views[None, :]

    return views


def _gallery_matrix(gallery, dim):
    """Stack the gallery vectors of length dim (others are ignored)."""

    usable = [
        np.asarray(stored, dtype=np.float32)
        for stored in gallery
        if np.asarray(stored).shape == (dim,)
    ]

    if not usable:
        return None

    return np.stack(usable)


def appearance_similarity(embedding, gallery):
    """
    Similarity (0..1) between a new embedding (one vector, or a 2-D
    array of several views of one object) and an object's gallery of
    remembered views (best matching pair wins). Vectors of a different
    length (old stored embeddings) are ignored.
    """

    if embedding is None or not gallery or embedder is None:
        return 0.0

    views = _as_views(embedding)

    if views.shape[1] != embedder.dim:
        return 0.0

    stored = _gallery_matrix(gallery, views.shape[1])

    if stored is None:
        return 0.0

    total = _similarity_matrix(views, stored)[0]

    return float(total.max())


def view_similarity(vector_a, vector_b):
    """Similarity (0..1) of two single appearance vectors."""

    return appearance_similarity(vector_a, [vector_b])


def similarity_parts(embedding, gallery):
    """
    Debug helper. Returns (total, global, local, colour) for the best
    matching pair of vectors, so you can see WHICH part gives a high
    score.
    """

    if embedding is None or not gallery or embedder is None:
        return 0.0, 0.0, 0.0, 0.0

    views = _as_views(embedding)

    if views.shape[1] != embedder.dim:
        return 0.0, 0.0, 0.0, 0.0

    stored = _gallery_matrix(gallery, views.shape[1])

    if stored is None:
        return 0.0, 0.0, 0.0, 0.0

    total, global_score, local_score, color_score = _similarity_matrix(
        views,
        stored
    )

    i, j = np.unravel_index(int(np.argmax(total)), total.shape)

    return (
        float(total[i, j]),
        float(global_score[i, j]),
        float(local_score[i, j]),
        float(color_score[i, j])
    )


def average_embeddings(vectors):
    """
    Average several appearance vectors of the SAME crop geometry (e.g.
    a registered photo at different simulated resolutions) into one.
    Each part is averaged and re-normalised on its own; part slots line
    up because the crop and mask are identical.
    """

    views = np.stack([np.asarray(v, dtype=np.float32) for v in vectors])

    global_part, color_part, local_part = _split_views(views)

    def unit(array, axis=-1):
        norm = np.linalg.norm(array, axis=axis, keepdims=True)
        return np.where(norm > 0, array / np.maximum(norm, 1e-12), 0.0)

    global_mean = unit(global_part.mean(axis=0))
    color_mean = unit(color_part.mean(axis=0))

    # a slot is only kept if it was used in every copy
    used = (np.abs(local_part).sum(axis=2) > 0).all(axis=0)

    local_mean = unit(local_part.mean(axis=0)) * used[:, None]

    return np.concatenate([
        global_mean,
        color_mean,
        local_mean.ravel()
    ]).astype(np.float32)


def is_good_view(det, frame_shape):
    """
    True if a detection is a clean view worth remembering in an object's
    gallery: YOLOE was fairly sure of it and the object isn't cut off by
    the edge of the frame.
    """

    if det.get("confidence", 1.0) < GALLERY_MIN_CONFIDENCE:
        return False

    height, width = frame_shape[:2]

    x1, y1, x2, y2 = det["bbox"]

    return (
        x1 > GALLERY_BORDER_MARGIN
        and y1 > GALLERY_BORDER_MARGIN
        and x2 < width - GALLERY_BORDER_MARGIN
        and y2 < height - GALLERY_BORDER_MARGIN
    )


def update_appearance(obj, embedding, good_view=True):
    """
    Keep a gallery of DIFFERENT views of the object:
      - a poor view (low confidence, cut off by the frame edge) is not
        stored, unless the gallery is still empty
      - a crop that looks nothing like the object (hand, wrong box)
        is skipped
      - a near-duplicate of a stored view refreshes that view
      - a genuinely new view is added (the first view is always kept)
    """

    if embedding is None:
        return

    gallery = obj["appearance"]

    if not gallery:

        gallery.append(embedding)

        return

    if not good_view:
        return

    if any(
        np.asarray(stored).shape != embedding.shape
        for stored in gallery
    ):

        # Gallery holds vectors of another length: start over
        obj["appearance"] = [embedding]

        return

    similarities = _similarity_matrix(
        embedding[None, :],
        np.stack(gallery)
    )[0][0]

    best_index = int(np.argmax(similarities))

    best = float(similarities[best_index])

    if best < GALLERY_MIN_SIMILARITY:

        # Probably a bad crop. If it keeps happening, the stored views
        # were the bad ones, so accept the new look.
        rejects = obj.get("appearance_rejects", 0) + 1

        obj["appearance_rejects"] = rejects

        if rejects >= GALLERY_MAX_REJECTS:

            obj["appearance"] = [embedding]
            obj["appearance_rejects"] = 0

        return

    obj["appearance_rejects"] = 0

    if best >= GALLERY_DUPLICATE_SIMILARITY:

        gallery[best_index] = embedding

        return

    gallery.append(embedding)

    if len(gallery) > APPEARANCE_GALLERY_SIZE:

        # drop the oldest, but keep the first view
        gallery.pop(1)


def push_recent_appearance(obj, embedding):
    """Remember the newest RECENT_VIEWS embeddings of an object."""

    if embedding is None:
        return

    recent = obj["recent_appearance"]

    recent.append(embedding)

    del recent[:-RECENT_VIEWS]


def compute_iou(box_a, box_b):

    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b

    inter_x1 = max(ax1, bx1)
    inter_y1 = max(ay1, by1)
    inter_x2 = min(ax2, bx2)
    inter_y2 = min(ay2, by2)

    inter_w = max(0.0, inter_x2 - inter_x1)
    inter_h = max(0.0, inter_y2 - inter_y1)

    intersection = inter_w * inter_h

    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)

    union = area_a + area_b - intersection

    if union <= 0:
        return 0.0

    return intersection / union


# ============================================================
# OBJECT CREATION
# ============================================================

def create_object(object_id, class_id):

    return {

        # Permanent internal Memora ID
        "object_id": object_id,

        "class_id": class_id,

        "tracker": None,

        "bbox": None,

        "status": "WAITING",

        "missed": 0,

        # Most recent ByteTrack ID linked to this object
        "yolo_id": None,

        # Gallery of recent appearance embeddings for re-identification
        "appearance": [],

        # The newest few embeddings only (RECENT_VIEWS). This is what the
        # object looks like NOW / just before it was lost.
        "recent_appearance": [],

        # How many times in a row a view was rejected as a bad crop
        "appearance_rejects": 0,

        # Last frame actually detected by YOLO
        "last_yolo_frame": None,
        "last_yolo_bbox": None,

        # Wall-clock time of the most recent YOLO detection
        "last_detected_at": None,

        # Video source ("RTSP" / "WEBCAM") of the most recent detection
        "last_source": None,

        # Last-seen image state
        "last_seen_saved": False,
        "last_seen_path": None,

        # Memora IDs of objects detected in the SAME frame as this one.
        # Two objects seen at the same time are certainly two different
        # physical objects, so if both look like a registered object,
        # only the one that looks MORE like it can be that object.
        "seen_with": set(),

        # Memora IDs of the other objects detected in this object's
        # LAST YOLO frame (the frame of its last-seen picture), used for
        # the "your phone was also in this picture" recall card.
        "last_frame_companions": set()

    }


# ============================================================
# DETECTION -> OBJECT MATCHING
# ============================================================

def match_detections_to_objects(detections, objects):
    """
    Decide which Memora object each YOLO detection belongs to.

    Order of matching:
      1. ByteTrack ID (same class, same yolo_id). Trusted outright if
         the object was visible last cycle and is still in the same
         place; otherwise it must also look like the object.
      2. Combined bounding-box overlap + appearance score, for
         detections whose ByteTrack ID is new to Memora.
      3. Anything still unmatched becomes a new object.

    Returns:
        assignments: {detection_index: object_id or None}
        (None means "create a new object")
    """

    assignments = {}
    claimed_objects = set()

    # (detection, object) pairs ByteTrack linked but appearance rejected
    rejected_pairs = set()

    # ----------------------------------------------------
    # STEP 1: ByteTrack ID matching
    # ----------------------------------------------------

    for det_index, det in enumerate(detections):

        if det["yolo_id"] is None:
            continue

        for object_id, obj in objects.items():

            if object_id in claimed_objects:
                continue

            if obj["class_id"] != det["class_id"]:
                continue

            if obj["yolo_id"] == det["yolo_id"]:

                reference_bbox = obj["bbox"]

                if reference_bbox is None:
                    reference_bbox = obj["last_yolo_bbox"]

                # Seen in the previous cycle and still in (almost) the
                # same place: it's the same physical object, even if a
                # hand or a new angle changed how it looks.
                continuous = (
                    obj["missed"] == 0
                    and reference_bbox is not None
                    and compute_iou(det["bbox"], reference_bbox)
                    >= BYTETRACK_TRUST_IOU
                )

                # Otherwise verify by appearance (only possible if both
                # sides have an embedding; else trust ByteTrack).
                if (
                    not continuous
                    and det["appearance"] is not None
                    and obj["appearance"]
                ):

                    verify_score = appearance_similarity(
                        det["appearance"],
                        obj["appearance"]
                    )

                    if verify_score < BYTETRACK_VERIFY_SIMILARITY:

                        print(
                            f"[ID CHECK] ByteTrack ID {det['yolo_id']} "
                            f"points to ID:{object_id}, but it looks "
                            f"different (similarity {verify_score:.2f}). "
                            "Not matching."
                        )

                        rejected_pairs.add((det_index, object_id))

                        break

                assignments[det_index] = object_id
                claimed_objects.add(object_id)

                break

    # ----------------------------------------------------
    # STEP 2: overlap + appearance matching
    # ----------------------------------------------------

    candidate_pairs = []

    for det_index, det in enumerate(detections):

        if det_index in assignments:
            continue

        for object_id, obj in objects.items():

            if object_id in claimed_objects:
                continue

            if obj["class_id"] != det["class_id"]:
                continue

            # Use the current CSRT box if tracking, otherwise the
            # last place YOLO actually saw the object.
            reference_bbox = obj["bbox"]

            if reference_bbox is None:
                reference_bbox = obj["last_yolo_bbox"]

            iou_score = 0.0

            if reference_bbox is not None:
                iou_score = compute_iou(det["bbox"], reference_bbox)

            if (det_index, object_id) in rejected_pairs:
                continue

            # A tracked object is still visible where its box is: it
            # can't be a new object that appeared somewhere else.
            if (
                obj["bbox"] is not None
                and iou_score < MIN_IOU_FOR_TRACKED_OBJECT
            ):
                continue

            app_score = appearance_similarity(
                det["appearance"],
                obj["appearance"]
            )

            if DEBUG_REID:
                _, global_part, local_part, colour_part = similarity_parts(
                    det["appearance"],
                    obj["appearance"]
                )
                print(
                    f"[RE-ID DEBUG] det {det_index} vs object "
                    f"ID:{object_id}: iou={iou_score:.2f} "
                    f"app={app_score:.2f} (global={global_part:.2f}, "
                    f"local={local_part:.2f}, colour={colour_part:.2f})"
                )

            if app_score < MIN_APPEARANCE_SIMILARITY:
                continue

            score = (
                WEIGHT_IOU * iou_score
                + WEIGHT_APPEARANCE * app_score
            )

            if score < MIN_MATCH_SCORE:
                continue

            candidate_pairs.append((score, det_index, object_id))

    # Ambiguity check: if a detection fits two objects almost equally
    # well, don't guess: it becomes a new object.
    scores_by_detection = {}

    for score, det_index, object_id in candidate_pairs:
        scores_by_detection.setdefault(det_index, []).append(score)

    ambiguous = set()

    for det_index, scores in scores_by_detection.items():

        ordered = sorted(scores, reverse=True)

        if len(ordered) > 1 and ordered[0] - ordered[1] < MATCH_MARGIN:

            ambiguous.add(det_index)

            print(
                f"[RE-ID] Detection {det_index} is ambiguous between "
                "similar objects; creating a new object."
            )

    candidate_pairs = [
        pair for pair in candidate_pairs
        if pair[1] not in ambiguous
    ]

    # Best matches first; each detection/object used at most once
    candidate_pairs.sort(reverse=True)

    for score, det_index, object_id in candidate_pairs:

        if det_index in assignments:
            continue

        if object_id in claimed_objects:
            continue

        assignments[det_index] = object_id
        claimed_objects.add(object_id)

        print(
            f"[RE-ID] Detection matched to object "
            f"ID:{object_id} (score {score:.2f})"
        )

    # ----------------------------------------------------
    # STEP 3: unmatched detections get a new object
    # ----------------------------------------------------

    for det_index in range(len(detections)):

        if det_index not in assignments:
            assignments[det_index] = None

    return assignments


def assign_yolo_id(objects, obj, yolo_id):
    """
    Link a ByteTrack ID to an object, and unlink it from any other
    object that still holds it, so one ID never points to two objects.
    """

    if yolo_id is not None:

        for other in objects.values():

            if other is not obj and other["yolo_id"] == yolo_id:
                other["yolo_id"] = None

    obj["yolo_id"] = yolo_id


# ============================================================
# LAST-SEEN IMAGE MANAGEMENT
# ============================================================

def delete_last_seen_image(obj):
    """
    Delete ONLY this object's previously saved last-seen image
    when YOLO detects the object again.
    """

    image_path = obj.get("last_seen_path")

    if image_path and os.path.exists(image_path):
        try:
            os.remove(image_path)
            print(f"[LAST SEEN] Deleted old image: {image_path}")
        except OSError as e:
            print(f"[LAST SEEN] Could not delete {image_path}: {e}")
            return False

    obj["last_seen_saved"] = False
    obj["last_seen_path"] = None

    return True


def render_last_seen_frame(
    obj,
    label="LAST SEEN",
    color=(0, 0, 255),
    name=None
):
    """
    Build the "last seen" picture for an object: the full frame from
    its most recent YOLO detection with its box drawn (red by default).
    name: text for the box (default: the users' name(s) for its class).
    Returns None if no YOLO frame is available.
    """

    last_frame = obj.get("last_yolo_frame")
    last_bbox = obj.get("last_yolo_bbox")

    if last_frame is None or last_bbox is None:
        return None

    output = last_frame.copy()

    x1, y1, x2, y2 = map(int, last_bbox)

    # Keep coordinates inside the image
    height, width = output.shape[:2]
    x1 = max(0, min(x1, width - 1))
    y1 = max(0, min(y1, height - 1))
    x2 = max(0, min(x2, width - 1))
    y2 = max(0, min(y2, height - 1))

    class_name = name or get_class_name(obj["class_id"])

    cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)

    cv2.putText(
        output,
        f"{class_name} | ID:{obj['object_id']} | {label}",
        (x1, max(y1 - 10, 20)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        color,
        2
    )

    return output


def save_last_seen_image(obj, objects=None):
    """
    Save the frame captured at this object's most recent YOLO
    detection. CSRT-estimated frames are deliberately NOT used.

    objects: all Memora objects, so the last-seen event can include
    the objects that were seen together with this one.
    """

    if obj.get("last_seen_saved"):
        return

    class_id = obj["class_id"]
    object_id = obj["object_id"]

    last_frame = obj.get("last_yolo_frame")
    last_bbox = obj.get("last_yolo_bbox")

    if last_frame is None or last_bbox is None:
        print(
            f"[LAST SEEN] Cannot save object {object_id}: "
            "no previous YOLO frame is available."
        )
        return

    os.makedirs(LAST_SEEN_DIR, exist_ok=True)

    class_name = get_class_name(class_id)

    output = render_last_seen_frame(obj)

    image_path = os.path.join(
        LAST_SEEN_DIR,
        f"object_{object_id}_last_seen.jpg"
    )

    try:
        saved = cv2.imwrite(image_path, output)

        if not saved:
            print(f"[LAST SEEN] Failed to write image: {image_path}")
            return

        obj["last_seen_saved"] = True
        obj["last_seen_path"] = image_path

        print(
            f"[LAST SEEN] Saved {class_name} "
            f"(ID:{object_id}) -> {image_path}"
        )

        notify_last_seen(obj, output, objects)

    except Exception as e:
        print(f"[LAST SEEN] Save error for object {object_id}: {e}")


# ============================================================
# SOURCE SWITCH HANDLING
# ============================================================

def reset_tracking_for_new_source(objects):
    """
    When the video source changes (RTSP <-> webcam) the old CSRT
    boxes no longer apply to the new view. Memora IDs and appearance
    signatures are kept so objects can still be re-identified.
    (ByteTrack's own state is cleared by the detection worker.)
    """

    for obj in objects.values():

        obj["tracker"] = None
        obj["bbox"] = None
        obj["status"] = "WAITING"


def reset_bytetrack_state():
    """
    Clear ByteTrack's memory after a video source change. Called only
    from the detection worker, the only thread that uses the model.
    """

    predictor = getattr(yolo_model, "predictor", None)
    trackers = getattr(predictor, "trackers", None)

    if trackers:

        for tracker in trackers:

            try:
                tracker.reset()
            except Exception:
                pass


# ============================================================
# DRAW YOLO + CSRT BOXES
# ============================================================

def draw_tracking_boxes(frame, objects):

    for object_id, obj in objects.items():

        if obj["bbox"] is None:
            continue

        if obj["status"] == "WAITING":
            continue

        x1, y1, x2, y2 = map(int, obj["bbox"])

        if obj["status"] == "YOLO":

            color = (0, 255, 0)
            label_type = "YOLOE"

        else:

            color = (0, 165, 255)
            label_type = "CSRT"

        class_name = get_class_name(obj["class_id"])

        yolo_id = obj["yolo_id"]

        label = (
            f"{class_name} | "
            f"ID:{object_id} | "
            f"YOLO:{yolo_id if yolo_id is not None else '--'} | "
            f"{label_type}"
        )

        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

        cv2.putText(
            frame,
            label,
            (x1, max(y1 - 10, 20)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            color,
            2
        )

    return frame


# ============================================================
# BACKGROUND DETECTION WORKER
# ============================================================

class DetectionWorker:
    """
    Runs the heavy work in its own thread, so the video window never
    waits for it:

        YOLOE + ByteTrack  ->  segmentation masks  ->  DINOv2 embeddings
        ->  CSRT tracker setup

    Whenever at least DETECTION_INTERVAL NEW frames have arrived since
    the last detection started, it takes the newest frame, processes it
    and leaves the result for the display loop (take_result()).
    The detection, re-identification and matching logic is unchanged.
    The display loop only applies finished results.
    """

    def __init__(self, stream):

        self.stream = stream
        self.lock = threading.Lock()
        self.result = None
        self.running = False
        self.thread = None

        # Set by the display loop when the video source changes, so the
        # ByteTrack state is cleared (only this thread touches YOLOE)
        self.reset_requested = threading.Event()

    def start(self):

        self.running = True

        self.thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="MemoraDetectionWorker"
        )

        self.thread.start()

        return self

    def stop(self):

        self.running = False

        if self.thread:

            self.thread.join(timeout=5)

    def request_reset(self):

        self.reset_requested.set()

        with self.lock:

            self.result = None

    def take_result(self):
        """Newest finished detection result, or None. Returned once."""

        with self.lock:

            result = self.result

            self.result = None

        return result

    # --------------------------------------------------------

    def _run(self):

        last_id = self.stream.frame_id

        while self.running:

            # Not enough new frames yet
            if self.stream.frame_id - last_id < DETECTION_INTERVAL:

                time.sleep(0.005)

                continue

            # Shared read-only frame: nothing in the detection cycle
            # modifies it (crops are copied)
            frame, frame_id, source = self.stream.peek()

            if frame is None:

                time.sleep(0.01)

                continue

            last_id = frame_id

            if self.reset_requested.is_set():

                self.reset_requested.clear()

                reset_bytetrack_state()

            try:

                result = self._process(frame, frame_id, source)

            except Exception:

                print("\nDetection worker error:")

                traceback.print_exc()

                time.sleep(0.5)

                continue

            with self.lock:

                self.result = result

    def _process(self, frame, frame_id, source):
        """
        One full detection cycle on one frame. Does not touch any
        Memora object, so it can run while the display loop keeps going.
        """

        if frame.shape[1] != FRAME_WIDTH or frame.shape[0] != FRAME_HEIGHT:

            frame = cv2.resize(frame, (FRAME_WIDTH, FRAME_HEIGHT))

        captured_at = time.time()

        # No classes= filter needed: set_classes() already
        # limits YOLOE to the target objects.
        # Read once: the model can be swapped while this cycle runs
        version = model_version
        model = yolo_model

        results = [] if model is None else model.track(
            frame,
            persist=True,
            tracker=TRACKER_CONFIG,
            conf=CONFIDENCE,
            iou=IOU,
            imgsz=IMG_SIZE,
            agnostic_nms=True,
            verbose=False
        )

        # -------------------------------------------------
        # Collect EVERY detection (not just the best
        # one per class)
        # -------------------------------------------------

        detections = []

        for result in results:

            boxes = result.boxes

            if boxes is None:
                continue

            # Segmentation polygons (frame coordinates), aligned with
            # the boxes. Used to blank the background before the
            # appearance embedding.
            polygons = (
                result.masks.xy
                if result.masks is not None
                else None
            )

            for i in range(len(boxes)):

                box = boxes[i]

                # YOLOE index -> TEXT PROMPT CLASS NAME
                class_id = result.names[int(box.cls[0].item())]

                confidence = float(box.conf[0].item())

                bbox = box.xyxy[0].cpu().numpy()

                yolo_id = None

                if boxes.id is not None:

                    yolo_id = int(boxes.id[i].item())

                polygon = None

                if (
                    polygons is not None
                    and i < len(polygons)
                    and len(polygons[i]) >= 3
                ):
                    polygon = polygons[i]

                detections.append({

                    "class_id": class_id,

                    "bbox": bbox,

                    "polygon": polygon,

                    "confidence": confidence,

                    "yolo_id": yolo_id,

                    # Filled in below
                    "appearance": None,
                    "tracker": None

                })

        # -------------------------------------------------
        # Embed every detection crop in one batch
        # -------------------------------------------------

        embeddings = embedder.embed(
            frame,
            [det["bbox"] for det in detections],
            [det["polygon"] for det in detections]
        )

        for det, embedding in zip(detections, embeddings):

            det["appearance"] = embedding

            # CSRT tracker started on the frame YOLO actually saw
            det["tracker"] = create_csrt_tracker(frame, det["bbox"])

        return {
            "frame": frame,
            "frame_id": frame_id,
            "source": source,
            "captured_at": captured_at,
            "model_version": version,
            "detections": detections
        }


def apply_detection_result(result, objects, next_object_id, frame):
    """
    Apply a finished detection result to the Memora objects (runs in
    the display loop; only cheap work happens here).

    result : dict from DetectionWorker.take_result()
    frame  : the newest frame, used to bring each new CSRT box up to
             date (the detection is a little older than this frame)

    Returns the updated next_object_id.
    """

    detections = result["detections"]

    # The frame YOLO actually detected on (for "last seen" pictures)
    yolo_snapshot = result["frame"]

    # =================================================
    # 3. MATCH DETECTIONS TO MEMORA OBJECTS
    # =================================================

    assignments = match_detections_to_objects(
        detections,
        objects
    )

    matched_object_ids = set()

    for det_index, det in enumerate(detections):

        object_id = assignments[det_index]

        # Brand-new object
        if object_id is None:

            object_id = next_object_id

            next_object_id += 1

            objects[object_id] = create_object(
                object_id,
                det["class_id"]
            )

            print(
                f"[NEW] {get_class_name(det['class_id'])} "
                f"-> Memora ID:{object_id}"
            )

        obj = objects[object_id]

        matched_object_ids.add(object_id)

        bbox = det["bbox"]

        # If this object had a saved last-seen image,
        # YOLO has detected it again: delete ONLY its image.
        if obj.get("last_seen_saved"):
            delete_last_seen_image(obj)

        # Save a fresh snapshot from THIS YOLO detection.
        # Do not update this snapshot using CSRT frames.
        obj["last_yolo_frame"] = yolo_snapshot
        obj["last_yolo_bbox"] = tuple(map(int, bbox))

        # Replace previous CSRT tracker
        tracker = det["tracker"]

        obj["tracker"] = tracker

        # Replace estimated coordinates
        obj["bbox"] = tuple(map(int, bbox))

        # The detection is slightly older than the frame on screen:
        # move the new tracker to the current frame so the box doesn't
        # jump backwards.
        if tracker is not None:

            success, moved = tracker.update(frame)

            if success:

                x, y, w, h = map(int, moved)

                obj["bbox"] = (x, y, x + w, y + h)

        obj["status"] = "YOLO"

        obj["missed"] = 0

        assign_yolo_id(objects, obj, det["yolo_id"])

        obj["last_detected_at"] = result["captured_at"]

        obj["last_source"] = result["source"]

        update_appearance(
            obj,
            det["appearance"],
            good_view=is_good_view(det, yolo_snapshot.shape)
        )

        push_recent_appearance(obj, det["appearance"])

    # Everything detected in this frame was present at the same time
    for object_id in matched_object_ids:

        seen_with = objects[object_id].setdefault("seen_with", set())

        seen_with.update(matched_object_ids)
        seen_with.discard(object_id)

        # This frame is now the object's last YOLO frame
        objects[object_id]["last_frame_companions"] = (
            matched_object_ids - {object_id}
        )

    # =================================================
    # 4. HANDLE OBJECTS NOT DETECTED THIS CYCLE
    # =================================================

    for object_id, obj in objects.items():

        if object_id in matched_object_ids:
            continue

        obj["missed"] += 1

        if obj["missed"] > MAX_CSRT_ESTIMATIONS:

            # This object has been absent for more than
            # MAX_CSRT_ESTIMATIONS detection cycles.
            # Save its last actual YOLO-detected frame once.
            save_last_seen_image(obj, objects)

            obj["tracker"] = None

            obj["bbox"] = None

            obj["status"] = "WAITING"

    return next_object_id


# ============================================================
# CSRT TRACKING THREAD
# ============================================================

class TrackingWorker:
    """
    Owns the Memora objects. On every new live frame it:

      1. moves every CSRT tracker to the object's new position
      2. applies a finished YOLOE detection, if one is available
      3. publishes the state for queries (submit_query) and the list of
         boxes for the window

    The window itself only plays the stream and draws self.boxes, so it
    never waits for CSRT or for detection.
    """

    def __init__(self, stream, detector):

        self.stream = stream
        self.detector = detector

        self.objects = {}
        self.next_object_id = 1

        # What the window draws: [(x1, y1, x2, y2, label, color), ...]
        # (replaced as a whole, so the window can read it without a lock)
        self.boxes = []

        self.last_source = None

        self.model_version = None

        self.running = False
        self.thread = None

    def start(self):

        self.running = True

        self.thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="MemoraTracker"
        )

        self.thread.start()

        return self

    def stop(self):

        self.running = False

        if self.thread:

            self.thread.join(timeout=5)

    # --------------------------------------------------------

    def _run(self):

        last_id = None

        while self.running:

            # Wait for a NEW frame
            if self.stream.frame_id == last_id:

                time.sleep(0.002)

                continue

            # Read-only view of the newest frame (no copy)
            frame, frame_id, source = self.stream.peek()

            if frame is None:

                time.sleep(0.01)

                continue

            last_id = frame_id

            try:

                self._step(frame, source)

            except Exception:

                print("\nTracking thread error:")

                traceback.print_exc()

                time.sleep(0.2)

    def _step(self, frame, source):

        objects = self.objects

        # ---------- video source switch (RTSP <-> webcam) ----------
        if source != self.last_source:

            if self.last_source is not None:

                print(
                    f"[SOURCE] {self.last_source} -> {source}. "
                    "Resetting active trackers."
                )

                reset_tracking_for_new_source(objects)

                self.detector.request_reset()

            self.last_source = source

        # =================================================
        # 1. CSRT: FOLLOW EVERY OBJECT ON THE LIVE FRAME
        # =================================================

        for obj in objects.values():

            if obj["tracker"] is None:
                continue

            success, bbox = obj["tracker"].update(frame)

            if success:

                x, y, w, h = map(int, bbox)

                obj["bbox"] = (x, y, x + w, y + h)

                obj["status"] = "CSRT"

            else:

                obj["tracker"] = None

                obj["bbox"] = None

                obj["status"] = "WAITING"

        # =================================================
        # 2. APPLY A FINISHED DETECTION (if there is one)
        # =================================================

        result = self.detector.take_result()

        if result is not None:

            # A result computed on the previous video source is
            # not valid for this one
            if result["source"] == source:

                # A new model restarts ByteTrack IDs, so forget the old ones
                if result["model_version"] != self.model_version:

                    for obj in objects.values():
                        obj["yolo_id"] = None

                    self.model_version = result["model_version"]

                self.next_object_id = apply_detection_result(
                    result,
                    objects,
                    self.next_object_id,
                    frame
                )

        # =================================================
        # 3. PUBLISH
        # =================================================

        # Clean (un-annotated) snapshot for submit_query()
        publish_state(objects, frame, source)

        self.boxes = self._build_boxes()

    def _build_boxes(self):

        boxes = []

        for object_id, obj in self.objects.items():

            if obj["bbox"] is None:
                continue

            if obj["status"] == "WAITING":
                continue

            # Drawn by CctvOverlay (api/cctv_overlay.py) in the object's
            # registered colour: solid = YOLO detected, dashed = CSRT
            boxes.append({
                "bbox": tuple(map(int, obj["bbox"])),
                "name": get_class_name(obj["class_id"]),
                "color": get_class_color(obj["class_id"]),
                "object_id": object_id,
                "yolo_id": obj["yolo_id"],
                "status": "YOLO" if obj["status"] == "YOLO" else "CSRT",
            })

        return boxes


# ============================================================
# CCTV + YOLOE SERVICE
# ============================================================

def detector_loop():
    """
    Runs the window. It only PLAYS the stream and draws the latest boxes:

        reader thread     -> newest frame from RTSP / webcam
        detection thread  -> YOLOE + DINOv2 (slow, results when ready)
        tracking thread   -> CSRT follows the objects on every live frame
        this loop         -> shows the live frame + the tracker's boxes

    Nothing here waits for detection or tracking.
    """

    global yolo_model
    global embedder
    global service_started
    global service_starting
    global stream

    detector = None
    tracker = None
    stop_watching = threading.Event()

    try:

        # Leave CPU cores free so the video window stays smooth while
        # the models run in the background
        if TORCH_THREADS:
            torch.set_num_threads(TORCH_THREADS)

        # Fail fast if CSRT isn't installed
        ensure_csrt_available()

        print("\nLoading appearance model...")

        embedder = AppearanceEmbedder()

        # Load the registered names before detection starts, then keep
        # checking for new ones
        refresh_target_classes()

        threading.Thread(
            target=watch_registered_names,
            args=(stop_watching,),
            daemon=True,
            name="MemoraClassWatcher"
        ).start()

        # ====================================================
        # START CCTV
        # ====================================================

        print("\nConnecting to CCTV...")

        stream = VideoSourceReader(RTSP_URL, WEBCAM_INDEX).start()

        # Wait until the first frame arrives

        while True:

            frame = stream.read()

            if frame is not None:
                break

            time.sleep(0.1)

        print(f"Memora video source connected: {stream.source}")

        service_started = True
        service_starting = False

        print("\n====================================")
        print("MEMORA OBJECT DETECTION SYSTEM")
        print("====================================")
        print("YOLOE + ByteTrack + CSRT + DINOv2 Re-ID")
        print("------------------------------------")
        print("CCTV display is running.")
        print("Press Q in the CCTV window to stop.")
        print("====================================")

        # ====================================================
        # CREATE DISPLAY WINDOW
        # ====================================================

        cv2.namedWindow("MEMORA CCTV", cv2.WINDOW_NORMAL)

        # ====================================================
        # START THE BACKGROUND THREADS
        # ====================================================

        detector = DetectionWorker(stream).start()

        tracker = TrackingWorker(stream, detector).start()

        # ====================================================
        # DISPLAY LOOP: play the stream, never wait
        # ====================================================

        last_shown_id = None

        overlay = CctvOverlay(FRAME_WIDTH, FRAME_HEIGHT)

        while True:

            # No new frame yet: keep the window responsive and wait
            if stream.frame_id == last_shown_id:

                if cv2.waitKey(2) & 0xFF == ord("q"):

                    print("\nStopping Memora detection service...")

                    break

                continue

            # Read-only view of the newest frame (no copy). Drawing
            # happens on the resized copy below, never on this frame.
            frame, frame_id, source = stream.peek()

            if frame is None:

                time.sleep(0.01)

                continue

            last_shown_id = frame_id

            display_frame = cv2.resize(
                frame,
                (DISPLAY_WIDTH, DISPLAY_HEIGHT)
            )

            # App-styled header, the tracker's newest boxes
            # (YOLOE / CSRT) and footer
            overlay.render(display_frame, tracker.boxes, source)

            cv2.imshow("MEMORA CCTV", display_frame)

            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):

                print("\nStopping Memora detection service...")

                break

    except Exception as e:

        print("\nDetector service error:", e)

        raise

    finally:

        stop_watching.set()

        service_started = False
        service_starting = False

        if tracker is not None:

            tracker.stop()

        if detector is not None:

            detector.stop()

        clear_state()

        if stream is not None:

            stream.stop()

            stream = None

        cv2.destroyAllWindows()

        print("\nMemora detection service stopped.")


# ============================================================
# QUERY INTERFACE
# ============================================================

STATUS_LIVE_CCTV = "live in cctv"
STATUS_LIVE_CAMERA = "live in camera"
STATUS_LAST_SEEN = "last_seen"
STATUS_NOT_FOUND = "not_found"
STATUS_UNKNOWN_OBJECT = "unknown_object"
STATUS_NOT_RUNNING = "service_not_running"
STATUS_NOT_REGISTERED = "not_registered"
STATUS_NOT_TRACKABLE = "not_trackable"
STATUS_REFERENCE_UNAVAILABLE = "reference_unavailable"

# The registered object itself was not found, but an object of the same
# class that does NOT look like it is visible right now / was seen before
STATUS_DIFFERENT_OBJECT_LIVE = "different_object_live"
STATUS_DIFFERENT_OBJECT_SEEN = "different_object_seen"

# Box colour (BGR) and label for "same class, but not your object"
NOT_YOURS_COLOR = (0, 165, 255)
NOT_YOURS_LABEL = "NOT YOURS"

LIVE_STATUS_BY_SOURCE = {
    "RTSP": STATUS_LIVE_CCTV,
    "WEBCAM": STATUS_LIVE_CAMERA
}

def publish_state(objects, frame, source):
    """
    Called by the detector loop once per frame. Stores a clean copy
    of the frame and light copies of the objects so submit_query()
    can read them safely from another thread.
    """

    snapshot_objects = [
        {
            "object_id": obj["object_id"],
            "class_id": obj["class_id"],
            "status": obj["status"],
            "bbox": obj["bbox"],
            "last_yolo_frame": obj["last_yolo_frame"],
            "last_yolo_bbox": obj["last_yolo_bbox"],
            "last_detected_at": obj["last_detected_at"],
            "last_source": obj["last_source"],
            "appearance": list(obj["appearance"]),
            "recent_appearance": list(obj["recent_appearance"]),
            "seen_with": set(obj.get("seen_with", ()))
        }
        for obj in objects.values()
    ]

    with state_lock:

        # Shared read-only frame: queries copy it before drawing
        shared_state["frame"] = frame
        shared_state["source"] = source
        shared_state["objects"] = snapshot_objects


def clear_state():

    with state_lock:

        shared_state["frame"] = None
        shared_state["source"] = None
        shared_state["objects"] = []


def _match_query_term(query):
    """
    Find which tracked object a question is about. Accepts the user's
    registered name ("mug"), the detector word ("cup"), or a known
    synonym of a detector word in use ("bag" when "backpack" is tracked).

    Returns (word found in the question, detector class) or (None, None).
    """

    if yolo_model is None or not query:
        return None, None

    text = query.lower()

    # word in the question -> detector class
    terms = {}

    for name in TARGET_CLASSES:
        terms[name] = detector_class(name)

    for prompt in ACTIVE_PROMPTS:
        terms.setdefault(prompt, prompt)

    for word, aliases in PROMPT_ALIASES.items():
        for alias in aliases:
            if alias in ACTIVE_PROMPTS:
                terms.setdefault(word, alias)
                break

    best = None

    for term, class_id in terms.items():

        match = re.search(
            rf"\b{re.escape(term)}(?:s|es)?\b",
            text
        )

        if match is None:
            continue

        candidate = (
            match.start(),
            -len(term),
            term,
            class_id
        )

        if best is None or candidate < best:
            best = candidate

    if best is None:
        return None, None

    return best[2], best[3]


def find_target_class(query):
    """The detector class a question is about (e.g. "mug?" -> "cup")."""

    return _match_query_term(query)[1]


def query_object_word(query, class_id):
    """
    What to CALL the object in an answer: the word the user used in the
    question ("where is my red mug" -> "mug"), else the registered
    name(s) for that detector class.
    """

    term, matched_class = _match_query_term(query)

    if term and matched_class == class_id:
        return term.split()[-1]

    return get_class_name(class_id)


def render_live_image(
    frame,
    live_objects,
    source,
    label="LIVE",
    color=(0, 255, 0),
    name=None
):
    """
    Draw the given currently visible objects (green by default) on a
    copy of the latest clean frame.
    name: text for the boxes (default: the users' name(s) for the class).
    """

    output = frame.copy()

    for obj in live_objects:

        x1, y1, x2, y2 = map(int, obj["bbox"])

        class_name = name or get_class_name(obj["class_id"])

        cv2.rectangle(output, (x1, y1), (x2, y2), color, 2)

        cv2.putText(
            output,
            f"{class_name} | ID:{obj['object_id']} | {label}",
            (x1, max(y1 - 10, 20)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            color,
            2
        )

    banner = (
        "LIVE - CCTV" if source == "RTSP" else "LIVE - CAMERA"
    )

    cv2.putText(
        output,
        banner,
        (20, 35),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (0, 255, 255),
        2
    )

    return output


# Words ignored when matching a registered name against a query
NAME_STOPWORDS = {"my", "the", "a", "an", "our", "your"}


def _normalise_word(word):
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    return word


def _words(text):
    return [
        _normalise_word(word)
        for word in re.findall(r"[a-z0-9]+", text.lower())
    ]


def name_matches_query(name, query):
    """
    True if every meaningful word of a registered name appears in
    the query ("red cup" matches "where is my red cup?").
    """

    name_words = [
        word for word in _words(name)
        if word not in NAME_STOPWORDS
    ]

    if not name_words:
        return False

    query_words = set(_words(query))

    return all(word in query_words for word in name_words)


def set_last_seen_callback(callback):
    """
    Register a function that is called with an event dict each time
    an object is saved as "last seen":
        {"class_id", "object_id", "image", "gallery", "recent",
         "seen_at" (epoch seconds), "source" ("RTSP"/"WEBCAM"/None)}
    """

    global last_seen_callback

    last_seen_callback = callback


def notify_last_seen(obj, image, objects=None):
    """
    Hand a last-seen event to the registered callback without
    blocking the detector loop.

    "siblings" holds the newest views of every object of the same class
    that was seen in the same frame as this one (certainly a different
    physical object), so the callback can tell which of them is the
    registered one.
    """

    callback = last_seen_callback

    if callback is None:
        return

    siblings = []

    for other_id in obj.get("seen_with", ()):

        other = (objects or {}).get(other_id)

        if other is None or other["class_id"] != obj["class_id"]:
            continue

        views = list(other["recent_appearance"] or other["appearance"])

        if views:
            siblings.append(views)

    # Every other object in the last-seen picture (any class), so the
    # callback can name them ("your phone was also in this picture")
    companions = []

    for other_id in obj.get("last_frame_companions", ()):

        other = (objects or {}).get(other_id)

        if other is None:
            continue

        companions.append({
            "class_id": other["class_id"],
            "views": list(
                other["recent_appearance"] or other["appearance"]
            )
        })

    event = {
        "class_id": obj["class_id"],
        "object_id": obj["object_id"],
        "image": image,
        "gallery": list(obj["appearance"]),
        "recent": list(obj["recent_appearance"]),
        "siblings": siblings,
        "companions": companions,
        "seen_at": obj["last_detected_at"] or time.time(),
        "source": obj["last_source"]
    }

    def run():

        try:
            callback(event)
        except Exception as e:
            print(f"[LAST SEEN] Callback error: {e}")

    threading.Thread(
        target=run,
        daemon=True,
        name="MemoraLastSeenCallback"
    ).start()


reference_classes = None


def detect_reference_object(image, class_id):
    """
    Find the registered object in a photo with YOLOE, asking for the
    detector word class_id. Of all detections the best one is the
    confident AND large one: the photo's main subject.

    Returns {"bbox", "polygon", "confidence", "class_id"} or None.
    """

    def work(model):
        # Independent of the live classes, so a brand-new name works at once
        _use_reference_prompt(model, class_id)
        detection = _main_subject(model, image)

        if detection is not None and (
            detection["confidence"] < REFERENCE_CONFIDENCE
        ):
            return None

        return detection

    return _with_reference_detector(work)


def detect_registered_object(image, name):
    """
    Find a registered object in a photo by its registered NAME: tries
    the name's detector word first (e.g. "mug" -> "cup"), then the
    other candidate words, then the user's own word.

    Returns (detection or None, word that found it or None).
    """

    preferred = detector_class(name)

    words = [preferred] + [
        word for word in prompt_candidates(name)
        if word != preferred
    ]

    for word in words:

        detection = detect_reference_object(image, word)

        if detection is not None:
            return detection, word

    return None, None


def crop_registered_photo(image, name):
    """
    Cut the registered object out of its photo with YOLOE, so only the
    object (not the table, the wall or other things) is compared later.

    Returns {"status", "image", "bbox", "class_id"}. status is one of:
      "ok"                the crop is in "image"
      "service_not_ready" the detector hasn't finished loading yet
      "unknown_class"     the name is empty
      "not_found"         YOLOE couldn't find the object in the photo
    """

    def failed(status):
        return {"status": status, "image": None, "bbox": None, "class_id": None}

    if embedder is None or image is None:
        return failed("service_not_ready")

    if not normalise_name(name):
        return failed("unknown_class")

    detection, _ = detect_registered_object(image, name)

    if detection is None:
        return failed("not_found")

    height, width = image.shape[:2]

    x1, y1, x2, y2 = detection["bbox"]

    pad_x = (x2 - x1) * REFERENCE_CROP_PADDING
    pad_y = (y2 - y1) * REFERENCE_CROP_PADDING

    x1 = int(max(0, x1 - pad_x))
    y1 = int(max(0, y1 - pad_y))
    x2 = int(min(width, x2 + pad_x))
    y2 = int(min(height, y2 + pad_y))

    if x2 - x1 < MIN_CROP_SIZE or y2 - y1 < MIN_CROP_SIZE:
        return failed("not_found")

    return {
        "status": "ok",
        "image": image[y1:y2, x1:x2].copy(),
        "bbox": (x1, y1, x2, y2),
        "class_id": detection["class_id"]
    }


def compute_reference_embedding(image, name, already_cropped=False):
    """
    Embed a user's registered photo. YOLOE finds the object (and its
    mask) so only the object itself is compared, the same as the CCTV
    crops.

    already_cropped=True: the image is already the object cut out of the
    photo (see crop_registered_photo). If YOLOE doesn't find the object
    again in it, the whole crop is used.
    already_cropped=False: a full photo. If the object isn't found in it,
    None is returned. The whole photo (table, wall, other things) is NOT
    used: its background would make any object of that class look similar.

    The image is also embedded as small, blurry, JPEG-compressed copies
    (like a tiny CCTV crop) and the vectors are averaged part by part,
    so a sharp phone photo still matches a small CCTV view. Every copy
    is also embedded mirrored.

    Returns None if the service isn't ready, the image is missing,
    the registered name is empty, or the object
    can't be found in the photo.
    """

    if embedder is None or image is None:
        return None

    if not normalise_name(name):
        return None

    height, width = image.shape[:2]

    detection, _ = detect_registered_object(image, name)

    if detection is not None:

        bbox = detection["bbox"]

        polygon = detection["polygon"]

    elif already_cropped:

        bbox = (0, 0, width, height)

        polygon = None

    else:

        return None

    # Sharp original + degraded copies that mimic small CCTV crops
    x1, y1, x2, y2 = bbox

    longest_side = max(x2 - x1, y2 - y1, 1)

    variants = [image]

    for target_size in REFERENCE_SIM_SIZES:

        scale = target_size / longest_side

        if scale >= 1:
            continue

        small = cv2.resize(
            image,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_AREA
        )

        # CCTV streams are compressed: add the same kind of artefacts
        ok, buffer = cv2.imencode(
            ".jpg",
            small,
            [cv2.IMWRITE_JPEG_QUALITY, REFERENCE_SIM_JPEG_QUALITY]
        )

        if ok:
            decoded = cv2.imdecode(buffer, cv2.IMREAD_COLOR)

            if decoded is not None:
                small = decoded

        variants.append(
            cv2.resize(
                small,
                (width, height),
                interpolation=cv2.INTER_LINEAR
            )
        )

    vectors = []

    for variant in variants:

        # No white balance: the image is mostly the object itself, so a
        # grey-world correction would wash out the object's own colour
        vector = embedder.embed(
            variant,
            [bbox],
            [polygon],
            flip=True,
            white_balance=False
        )[0]

        if vector is not None:
            vectors.append(vector)

    if not vectors:
        return None

    return average_embeddings(vectors)


def _result(status, image=None, **extra):

    result = {
        "image": image,
        "status": status,
        "registered_object_id": None,
        "name": None,
        "similarity": None,
        "seen_at": None,
        "other_objects_seen": False,
        # class of the asked-about object (e.g. "backpack")
        "class_name": None,
        # True when a DIFFERENT object of that class is visible right now
        "other_live": False,
        # video source the image/answer refers to ("RTSP" / "WEBCAM")
        "source": None
    }

    result.update(extra)

    return result


def _to_local_datetime(timestamp):

    if not timestamp:
        return None

    return datetime.fromtimestamp(timestamp).astimezone()


def _select_candidates(query, references):
    """
    Which of the user's registered objects is the query about?
    A full name match wins over a class match.
    """

    query_class = find_target_class(query)

    by_name = []
    by_class = []

    for reference in references:

        entry = dict(reference)

        entry["class_id"] = detector_class(reference["name"])

        if name_matches_query(reference["name"], query):
            by_name.append(entry)

        elif query_class is not None and entry["class_id"] == query_class:
            by_class.append(entry)

    return by_name or by_class


def _search_by_class(query, frame, source, objects):
    """
    Class-only search (no registered photos): used when
    submit_query() is called without references.
    """

    class_id = find_target_class(query)

    if class_id is None:
        return _result(STATUS_UNKNOWN_OBJECT)

    matching = [
        obj for obj in objects
        if obj["class_id"] == class_id
    ]

    live_objects = [
        obj for obj in matching
        if obj["status"] in ("YOLO", "CSRT")
        and obj["bbox"] is not None
    ]

    if live_objects:

        return _result(
            LIVE_STATUS_BY_SOURCE.get(source, STATUS_LIVE_CAMERA),
            render_live_image(frame, live_objects, source)
        )

    seen_objects = [
        obj for obj in matching
        if obj["last_yolo_frame"] is not None
        and obj["last_yolo_bbox"] is not None
    ]

    if seen_objects:

        latest = max(
            seen_objects,
            key=lambda obj: obj["last_detected_at"] or 0
        )

        return _result(
            STATUS_LAST_SEEN,
            render_last_seen_frame(latest),
            seen_at=_to_local_datetime(latest["last_detected_at"])
        )

    return _result(STATUS_NOT_FOUND)


def search_object(query, references=None):
    """
    Full search. Returns a dict:
        image                 BGR numpy array or None
        status                see submit_query()
        registered_object_id  id of the matched registered object
        name                  its name
        similarity            appearance similarity (0..1)
        seen_at               datetime for "last_seen" and
                              "different_object_seen" results
        other_objects_seen    True if objects of that class were seen
                              that don't look like the registered one
        other_live            True if such a different object is
                              visible right now
        class_name            the object's class (e.g. "backpack")
        source                "RTSP" / "WEBCAM" the answer refers to

    references: the user's registered objects, each a dict:
        {"id", "name",
         "embedding" (None, one vector, or a 2-D array of several views),
         "last_seen": {"image_path", "seen_at"} (or None)}
    When given, an object only counts if it looks like the
    registered photo. When None, only the class is checked.

    Registered embeddings made by an older version of the appearance
    model have a different length: check them with
    is_current_embedding() and recompute with
    compute_reference_embedding() (older ones never match).
    """

    with state_lock:

        frame = shared_state["frame"]
        source = shared_state["source"]
        objects = list(shared_state["objects"])

    if frame is None or embedder is None:
        return _result(STATUS_NOT_RUNNING)

    if references is None:
        return _search_by_class(query, frame, source, objects)

    # ---------- 1. Is the object registered? ----------
    candidates = _select_candidates(query, references)

    if not candidates:
        return _result(STATUS_NOT_REGISTERED)

    trackable = [
        c for c in candidates
        if c["class_id"] is not None
    ]

    if not trackable:
        return _result(
            STATUS_NOT_TRACKABLE,
            name=candidates[0]["name"],
            registered_object_id=candidates[0]["id"]
        )

    usable = [
        c for c in trackable
        if c.get("embedding") is not None
    ]

    if not usable:
        return _result(
            STATUS_REFERENCE_UNAVAILABLE,
            name=trackable[0]["name"],
            registered_object_id=trackable[0]["id"]
        )

    # ---------- 2. Compare every tracked object of that class ----------
    live_matches = []
    seen_matches = []

    # Memora objects of the asked-about class(es); an object that matches
    # NONE of the candidates is "the same kind of object, but not yours"
    class_objects = {}
    matched_ids = set()

    # Every registered object of the user (not only the one asked about),
    # so a tracked object is credited to the registered object it looks
    # MOST like.
    registered_pool = []

    for reference in references:

        pool_class = detector_class(reference["name"])

        if pool_class and reference.get("embedding") is not None:

            registered_pool.append((
                reference["id"],
                pool_class,
                reference["embedding"]
            ))

    for candidate in usable:

        for obj in objects:

            if obj["class_id"] != candidate["class_id"]:
                continue

            is_live = (
                obj["status"] in ("YOLO", "CSRT")
                and obj["bbox"] is not None
            )

            has_image = (
                obj["last_yolo_frame"] is not None
                and obj["last_yolo_bbox"] is not None
            )

            if not (is_live or has_image):
                continue

            class_objects[obj["object_id"]] = (obj, is_live)

            # What the object looks like NOW (or just before it was
            # lost), not everything it has ever looked like
            current_views = (
                obj.get("recent_appearance") or obj["appearance"]
            )

            similarity = appearance_similarity(
                candidate["embedding"],
                current_views
            )

            if DEBUG_REID:
                total, global_part, local_part, colour_part = (
                    similarity_parts(
                        candidate["embedding"],
                        current_views
                    )
                )
                print(
                    f"[REGISTERED DEBUG] '{candidate['name']}' vs "
                    f"object ID:{obj['object_id']} "
                    f"({'live' if is_live else 'not live'}): "
                    f"similarity={similarity:.2f} "
                    f"(global={global_part:.2f}, local={local_part:.2f}, "
                    f"colour={colour_part:.2f})"
                )

            if similarity < REGISTERED_MATCH_THRESHOLD:
                continue

            # Does ANOTHER registered object of this class match this
            # tracked object clearly better? Then it is that one.
            rival_similarity = max(
                (
                    appearance_similarity(
                        rival_embedding,
                        current_views
                    )
                    for rival_id, rival_class, rival_embedding
                    in registered_pool
                    if rival_id != candidate["id"]
                    and rival_class == candidate["class_id"]
                ),
                default=0.0
            )

            if rival_similarity > similarity + REGISTERED_MARGIN:

                if DEBUG_REID:
                    print(
                        f"[REGISTERED DEBUG] object "
                        f"ID:{obj['object_id']} looks more like "
                        f"another registered object "
                        f"({rival_similarity:.2f} vs {similarity:.2f}); "
                        f"not '{candidate['name']}'."
                    )

                continue

            matched_ids.add(obj["object_id"])

            if is_live:
                live_matches.append((similarity, obj, candidate))

            else:
                seen_matches.append((similarity, obj, candidate))

    # Same class, but none of the registered objects asked about
    different_live = []
    different_seen = []

    for object_id, (obj, is_live) in class_objects.items():

        if object_id in matched_ids:
            continue

        if is_live:
            different_live.append(obj)
        else:
            different_seen.append(obj)

    class_name = query_object_word(query, trackable[0]["class_id"])

    other_live = bool(different_live)

    # ---------- 3. Same object visible right now? ----------
    if live_matches:

        # Everything visible right now is in the same frame, so these
        # are all different physical objects: only the one that looks
        # MOST like the registered photo is the user's object. Another
        # object of the same class that also passes the threshold is
        # NOT shown.
        best_similarity, best_obj, best_candidate = max(
            live_matches,
            key=lambda match: match[0]
        )

        if DEBUG_REID and len(live_matches) > 1:
            print(
                f"[REGISTERED DEBUG] {len(live_matches)} live objects "
                f"pass the threshold; showing only the best "
                f"(ID:{best_obj['object_id']}, {best_similarity:.2f})."
            )

        return _result(
            LIVE_STATUS_BY_SOURCE.get(source, STATUS_LIVE_CAMERA),
            # Box labelled with the user's own name ("mug", not "cup")
            render_live_image(
                frame,
                [best_obj],
                source,
                name=best_candidate["name"]
            ),
            registered_object_id=best_candidate["id"],
            name=best_candidate["name"],
            similarity=best_similarity,
            class_name=class_name,
            other_objects_seen=bool(different_live or different_seen)
        )

    # ---------- 4. Same object among the last-seen images? ----------
    if seen_matches:

        chosen = _pick_last_seen_match(seen_matches)

        if chosen is not None:

            similarity, obj, candidate = chosen

            return _result(
                STATUS_LAST_SEEN,
                render_last_seen_frame(obj, name=candidate["name"]),
                registered_object_id=candidate["id"],
                name=candidate["name"],
                similarity=similarity,
                seen_at=_to_local_datetime(obj["last_detected_at"]),
                class_name=class_name,
                other_live=other_live,
                source=source,
                other_objects_seen=bool(different_live or different_seen)
            )

    # ---------- 5. Saved last-seen records (e.g. before a restart) ----------
    stored = []

    for candidate in trackable:

        record = candidate.get("last_seen")

        if record:
            stored.append((record["seen_at"].timestamp(), candidate, record))

    for _, candidate, record in sorted(
        stored,
        key=lambda item: item[0],
        reverse=True
    ):

        image = cv2.imread(record["image_path"])

        if image is None:
            continue

        return _result(
            STATUS_LAST_SEEN,
            image,
            registered_object_id=candidate["id"],
            name=candidate["name"],
            seen_at=record["seen_at"],
            class_name=class_name,
            other_live=other_live,
            source=source,
            other_objects_seen=bool(different_live or different_seen)
        )

    # ---------- 6. Only a DIFFERENT object of that class, visible now ----------
    if different_live:

        return _result(
            STATUS_DIFFERENT_OBJECT_LIVE,
            render_live_image(
                frame,
                different_live,
                source,
                label=NOT_YOURS_LABEL,
                color=NOT_YOURS_COLOR,
                name=class_name
            ),
            name=usable[0]["name"],
            registered_object_id=usable[0]["id"],
            class_name=class_name,
            source=source,
            other_live=True,
            other_objects_seen=True
        )

    # ---------- 7. Only a DIFFERENT object of that class, seen before ----------
    if different_seen:

        latest = max(
            different_seen,
            key=lambda obj: obj["last_detected_at"] or 0
        )

        return _result(
            STATUS_DIFFERENT_OBJECT_SEEN,
            render_last_seen_frame(
                latest,
                label=NOT_YOURS_LABEL,
                color=NOT_YOURS_COLOR,
                name=class_name
            ),
            name=usable[0]["name"],
            registered_object_id=usable[0]["id"],
            seen_at=_to_local_datetime(latest["last_detected_at"]),
            class_name=class_name,
            source=latest.get("last_source"),
            other_objects_seen=True
        )

    # ---------- 8. Never seen anything of that class ----------
    return _result(
        STATUS_NOT_FOUND,
        name=usable[0]["name"],
        registered_object_id=usable[0]["id"],
        class_name=class_name,
        other_objects_seen=False
    )


def _pick_last_seen_match(seen_matches):
    """
    Choose which last-seen object is the user's registered object.

    Normally the most recent one (the object may have been tracked under
    several IDs over time, and the newest place is what the user wants).
    BUT if a match was seen in the SAME frame as another match that looks
    clearly more like the registered photo, the two were different
    physical objects and the weaker one is skipped: e.g. two backpacks
    side by side, only one of them registered.

    seen_matches: list of (similarity, obj, candidate).
    Returns one of them, or None.
    """

    by_id = {
        match[1]["object_id"]: match
        for match in seen_matches
    }

    for match in sorted(
        seen_matches,
        key=lambda m: m[1]["last_detected_at"] or 0,
        reverse=True
    ):

        similarity, obj, candidate = match

        beaten = False

        for other_id in obj.get("seen_with", ()):

            other = by_id.get(other_id)

            if (
                other is not None
                and other[2]["id"] == candidate["id"]
                and other[0] > similarity + REGISTERED_MARGIN
            ):

                beaten = True

                if DEBUG_REID:
                    print(
                        f"[REGISTERED DEBUG] last-seen object "
                        f"ID:{obj['object_id']} ({similarity:.2f}) was "
                        f"seen together with ID:{other_id} "
                        f"({other[0]:.2f}), which looks more like "
                        f"'{candidate['name']}'. Skipping it."
                    )

                break

        if not beaten:
            return match

    return None


def submit_query(query, references=None):
    """
    Answer a question like "where is my cup?".

    With references (the user's registered objects):
      0. Is the object registered? If not -> "not_registered".
      1. Is the SAME object (matching the registered photo) visible
         right now? -> live image + "live in cctv" / "live in camera".
         If several objects of that class are visible, only the one
         that looks most like the registered photo is shown.
      2. Otherwise compare the last-seen image of every tracked object
         of that class with the registered photo -> "last_seen".
         (A look-alike seen in the same frame as a better match is
         skipped.)
      3. Otherwise, a DIFFERENT object of the same class is visible
         right now -> "different_object_live" (image of that object).
      4. Otherwise, a DIFFERENT object of the same class was seen
         before -> "different_object_seen" (its last-seen image).
      5. Otherwise -> "not_found" (nothing of that class seen).

    Without references, only the class is checked.

    Returns (image, status). status is one of:
      "live in cctv", "live in camera", "last_seen",
      "different_object_live", "different_object_seen", "not_found",
      "not_registered", "not_trackable", "reference_unavailable",
      "unknown_object", "service_not_running"

    Use search_object() for extra details (name, last-seen time, ...).
    """

    result = search_object(query, references)

    return result["image"], result["status"]


def image_to_jpeg_bytes(image):
    """
    Convenience for web APIs: encode the image returned by
    submit_query() as JPEG bytes (None if there is no image).
    """

    if image is None:
        return None

    ok, buffer = cv2.imencode(".jpg", image)

    if not ok:
        return None

    return buffer.tobytes()


# ============================================================
# START SERVICE
# ============================================================

def start_detector():

    global service_starting

    with service_lock:

        if service_started or service_starting:
            return

        service_starting = True

        thread = threading.Thread(
            target=detector_loop,
            daemon=True,
            name="MemoraDetector"
        )

        thread.start()

        print("Memora detector thread launched.")