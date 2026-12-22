"""
Guided-recall cards: shown when the user still can't find an object
after Memora showed its last-seen picture (or never saw it on CCTV).

The cards walk the user back through the moment, using memory
techniques from psychology:

  1. companion  - other objects in the same picture (spreading activation:
                  linked memories pull each other up)
  2. context    - the picture + time, "what were you doing then?"
                  (context reinstatement, from the Cognitive Interview)
  3. after      - "where did you go after?" (recall in a new order)
  4. doorway    - room changes (event boundaries / the doorway effect)
  5. busy       - interruptions, full hands (absent-minded action slips)
  6. habit      - the object's usual spot (habit memory)
  7. rest       - take a break (stress hurts recall; incubation helps)

The app shows them as a stack of cards; swiping left shows the next one.
"""

import base64
import hashlib
import os
import re
import threading
import time
import traceback
from collections import OrderedDict

from django.utils import timezone

from . import tts_service
from .detector_service import name_matches_query
from .models import LastSeen, RegisteredObjects


# ======================================================
# LAST ANSWER, KEPT IN MEMORY ONLY
# ======================================================
# The last-seen picture from the user's latest "where is my ..." answer,
# so the cards can show it even when the LastSeen table is empty (the
# database hook is off while testing). Nothing is written to disk; it is
# forgotten after ANSWER_TTL_SECONDS or when the server restarts. One
# entry per user and object: a newer answer replaces the older one.

ANSWER_TTL_SECONDS = 2 * 60 * 60

_answers = {}
_answers_lock = threading.Lock()


def _answer_key(user_id, name):
    return (user_id, (name or "").strip().lower())


def remember_answer(user_id, name, image_b64, seen_at, source=""):
    """
    Keep the last-seen picture Memora just showed for this object.
    seen_at: datetime (or None); source: "cctv" / "camera" / "".
    """

    if not name or not image_b64:
        return

    with _answers_lock:
        now = time.monotonic()

        # Drop expired answers so memory doesn't grow while testing
        for key in [k for k, v in _answers.items()
                    if now - v["saved"] > ANSWER_TTL_SECONDS]:
            del _answers[key]

        _answers[_answer_key(user_id, name)] = {
            "image": image_b64,
            "seen_at": seen_at,
            "source": source or "",
            "saved": now,
        }


def recent_answer(user_id, name):
    """The remembered answer for this object, or None."""

    with _answers_lock:
        answer = _answers.get(_answer_key(user_id, name))

        if answer and time.monotonic() - answer["saved"] <= ANSWER_TTL_SECONDS:
            return answer

    return None


# ======================================================
# CARD AUDIO (TTS), SAVED TO REUSE
# ======================================================
# Every card is read aloud. Its audio is made once with the TTS service
# and saved as tts_cache/cards/<audio_id>.mp3; after that the same file
# is reused for every user who gets the same card. audio_id is a hash
# of the spoken words + the voice settings, so a new voice or new wording
# simply gets a new file. Most cards never change ("Where did you go
# next?"); the picture card has the time in it, so at most
# MAX_CARD_AUDIO_FILES files are kept and the oldest are deleted.

CARD_AUDIO_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "tts_cache",
    "cards",
)

MAX_CARD_AUDIO_FILES = 100

_AUDIO_ID_RE = re.compile(r"^[0-9a-f]{16}$")

# audio_id -> words, for the cards this server made (so only OUR card
# text can ever be sent to the TTS service, never arbitrary text)
_card_texts = OrderedDict()
_card_texts_lock = threading.Lock()
MAX_CARD_TEXTS = 500

# One lock per audio_id: the same audio is never generated twice at once
_audio_locks = {}
_audio_locks_guard = threading.Lock()


def card_speech(card):
    """What is read aloud for a card: the question, then the tip."""

    return " ".join(
        part.strip() for part in (card.get("question"), card.get("hint"))
        if part and part.strip()
    )


def audio_id_for(text):

    key = "|".join([
        text,
        str(tts_service.TTS_MODEL),
        str(tts_service.VOICE),
        str(tts_service.SPEED),
        str(tts_service.OUTPUT_FORMAT),
    ])

    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _register_text(audio_id, text):

    with _card_texts_lock:
        _card_texts[audio_id] = text
        _card_texts.move_to_end(audio_id)

        while len(_card_texts) > MAX_CARD_TEXTS:
            _card_texts.popitem(last=False)


def card_audio_path(audio_id):

    return os.path.join(
        CARD_AUDIO_DIR, f"{audio_id}.{tts_service.OUTPUT_FORMAT}"
    )


def _lock_for(audio_id):

    with _audio_locks_guard:
        return _audio_locks.setdefault(audio_id, threading.Lock())


def _trim_audio_files():
    """Keep only the newest MAX_CARD_AUDIO_FILES card audio files."""

    try:
        files = [
            os.path.join(CARD_AUDIO_DIR, name)
            for name in os.listdir(CARD_AUDIO_DIR)
            if not name.endswith(".tmp")
        ]
    except OSError:
        return

    if len(files) <= MAX_CARD_AUDIO_FILES:
        return

    files.sort(key=lambda path: os.path.getmtime(path))

    for path in files[:len(files) - MAX_CARD_AUDIO_FILES]:
        try:
            os.remove(path)
        except OSError:
            pass


def get_card_audio(audio_id):
    """
    The audio bytes of one card: read from the saved file, or made once
    with the TTS service and saved. None if the id is unknown or the TTS
    service failed (nothing is saved then, so it is retried next time).
    """

    if not audio_id or not _AUDIO_ID_RE.match(audio_id):
        return None

    path = card_audio_path(audio_id)

    with _lock_for(audio_id):

        if os.path.exists(path):
            # Touch it so the trimming keeps recently used cards
            try:
                os.utime(path)
            except OSError:
                pass

            with open(path, "rb") as file:
                return file.read()

        with _card_texts_lock:
            text = _card_texts.get(audio_id)

        if not text:
            return None

        audio_b64 = tts_service.generate_audio(text)

        if not audio_b64:
            return None

        audio = base64.b64decode(audio_b64)

        os.makedirs(CARD_AUDIO_DIR, exist_ok=True)

        # Write to a temp file first so a half-written file is never used
        temp_path = path + ".tmp"
        with open(temp_path, "wb") as file:
            file.write(audio)
        os.replace(temp_path, path)

        print(f"[CARD AUDIO] Saved {path}")

    _trim_audio_files()

    return audio


def prepare_card_audio(cards):
    """
    Make the audio of every card in the background, so it is ready by
    the time the user swipes to it. Cards already saved are skipped.
    """

    missing = [
        card["audio_id"] for card in cards
        if card.get("audio_id")
        and not os.path.exists(card_audio_path(card["audio_id"]))
    ]

    if not missing:
        return

    def run():
        for audio_id in missing:
            try:
                get_card_audio(audio_id)
            except Exception:
                traceback.print_exc()

    threading.Thread(
        target=run, daemon=True, name="MemoraCardAudio"
    ).start()


# "I still can't find it", "it's not there", "hindi ko pa rin mahanap" ...
STILL_CANT_FIND_PATTERNS = [
    r"\bstill\s+(?:can['’]?t|cannot|can\s+not|couldn['’]?t|could\s+not|didn['’]?t|did\s+not|haven['’]?t|have\s+not)\s+(?:find|see|locate|found)\b",
    r"\b(?:can['’]?t|cannot|couldn['’]?t|could\s+not)\s+(?:find|see|locate)\s+(?:it|them)\b",
    r"\b(?:it['’]?s|it\s+is|they['’]?re|they\s+are)\s+not\s+(?:there|here)\b",
    r"\bnot\s+(?:there|here)\s+anymore\b",
    r"\bstill\s+(?:missing|lost|not\s+found)\b",
    r"\b(?:i\s+)?(?:still\s+)?(?:don['’]?t|do\s+not)\s+(?:know|remember)\s+where\s+i\s+(?:put|left)\b",
    # Tagalog / Taglish
    r"\b(?:hindi|di)\s+ko\s+(?:pa\s+rin\s+|parin\s+)?(?:mahanap|makita|nakita|nahanap)\b",
    r"\bwala\s+(?:pa\s+rin|parin|doon|dun|don|roon|run)\b",
    r"\bnawawala\s+(?:pa\s+rin|parin)\b",
]


def is_still_cant_find(text):
    """True if the user says they still can't find their object."""

    text = (text or "").lower().strip()

    return any(re.search(pattern, text) for pattern in STILL_CANT_FIND_PATTERNS)


# ======================================================
# WHICH OBJECT?
# ======================================================

def resolve_object(user, query, last_find_query=None):
    """
    The registered object the user means: named in this message
    ("I still can't find my wallet"), or else the one from their last
    "where is my ..." question. Returns None if it can't tell.
    """

    registered = list(RegisteredObjects.objects.filter(user=user))

    for text in (query, last_find_query):

        if not text:
            continue

        matches = [r for r in registered if name_matches_query(r.name, text)]

        if matches:
            # "red cup" beats "cup" when both match
            return max(matches, key=lambda r: len(r.name))

    return None


# ======================================================
# CARD TEXT
# ======================================================

def _format_time(seen_at):

    if seen_at is None:
        return None

    if timezone.is_aware(seen_at):
        seen_at = timezone.localtime(seen_at)

    return seen_at.strftime("%B %d, %Y at %I:%M %p")


def _short_time(seen_at):
    """'3:42 PM on December 2' (fits on a card)."""

    if seen_at is None:
        return None

    if timezone.is_aware(seen_at):
        seen_at = timezone.localtime(seen_at)

    hour = seen_at.strftime("%I").lstrip("0")

    return (
        f"{hour}:{seen_at.strftime('%M %p')} on "
        f"{seen_at.strftime('%B')} {seen_at.day}"
    )


def _join(items):

    if len(items) == 1:
        return items[0]

    return ", ".join(items[:-1]) + " and " + items[-1]


def _companion_text(companions):
    """
    [{"name": "phone", "registered": True}]
        -> "Your phone was also in this picture."
    """

    phrases = [
        f"your {c['name']}" if c.get("registered")
        else f"a {c['name']}"
        for c in companions
    ]

    verb = "were" if len(phrases) > 1 else "was"

    sentence = f"{_join(phrases)} {verb} also in this picture."

    return sentence[0].upper() + sentence[1:]


def _card(kind, question, hint="", show_image=False):

    card = {
        "id": kind,
        "kind": kind,
        "question": question,
        "hint": hint,
        # True: show the last-seen picture on this card
        "show_image": show_image,
    }

    # The card's spoken audio: GET /api/card_audio/?id=<audio_id>
    speech = card_speech(card)
    card["audio_id"] = audio_id_for(speech)
    _register_text(card["audio_id"], speech)

    return card


def build_cards(registered):
    """
    The recall cards for one registered object, in the order they are
    shown. Returns a dict the app can render directly:

    {
      "object":   {"id", "name", "color"},
      "image":    base64 JPEG of the last-seen picture, or None,
      "image_type": "image/jpeg" or None,
      "seen_at":  ISO time or None,
      "seen_at_text": "December 02, 2026 at 03:42 PM" or None,
      "source":   "cctv" / "camera" / "",
      "cards":    [{"id", "kind", "question", "hint", "show_image",
                    "audio_id"}, ...]
    }
    """

    name = registered.name

    record = LastSeen.objects.filter(registered_object=registered).first()

    image_b64 = None
    seen_at = None
    source = ""
    companions = []

    if record and record.image:
        try:
            with record.image.open("rb") as image_file:
                image_b64 = base64.b64encode(image_file.read()).decode("utf-8")
            seen_at = record.seen_at
            source = record.source
            companions = list(record.companions or [])
        except (OSError, ValueError):
            image_b64 = None

    if not image_b64:
        # No saved last-seen: use the picture from the user's latest
        # "where is my ..." answer, if Memora showed one recently.
        # (It doesn't say which other objects were in the picture.)
        answer = recent_answer(registered.user_id, name)

        if answer:
            image_b64 = answer["image"]
            seen_at = answer["seen_at"]
            source = answer["source"]

    when = _format_time(seen_at)
    source_name = "camera" if source == "camera" else "CCTV"

    cards = []

    if image_b64:

        # 1. Other objects in the same picture
        if companions:
            together = (
                "Did you pick them up together?"
                if len(companions) == 1 else
                "Did you pick any of them up together?"
            )

            cards.append(_card(
                "companion",
                f"{_companion_text(companions)} {together}",
                "If you did, check where you left "
                + (
                    f"your {companions[0]['name']}."
                    if companions[0].get("registered") else
                    f"the {companions[0]['name']}."
                ),
                show_image=True,
            ))

        # 2. Back to the moment: picture + time
        cards.append(_card(
            "context",
            (
                f"Your {name} was last seen here at {_short_time(seen_at)}. "
                "What were you doing then?"
                if when else
                f"This is where your {name} was last seen. "
                "What were you doing then?"
            ),
            "Picture that moment: where you stood, what you were holding, "
            "who was with you.",
            show_image=True,
        ))

    else:
        # Never seen on CCTV: start from the user's own memory
        cards.append(_card(
            "context",
            f"I haven't seen your {name} on the {source_name}. "
            "When do you last remember having it?",
            "Think of the last time you used it: where you were and what "
            "you were doing.",
        ))

    cards.extend([
        _card(
            "after",
            "What did you do right after that? Where did you go next?",
            "Go step by step. Small details often bring back the moment "
            "you put it down.",
        ),
        _card(
            "doorway",
            "Did you walk into another room or go outside right after?",
            "Things are often set down when we pass through a doorway: "
            "the bathroom, the bedroom, the door, the car.",
        ),
        _card(
            "busy",
            "Were you busy or interrupted? Were your hands full?",
            "When your mind is on something else, it's easy to put "
            "things down without noticing.",
        ),
        _card(
            "habit",
            f"Where do you usually keep your {name}?",
            "Check its usual spot, and the places near it, like pockets, "
            "bags and tables.",
        ),
        _card(
            "rest",
            "Still not found? Take a short break.",
            "Memories often come back when you stop trying hard. Ask me "
            "again anytime.",
        ),
    ])

    return {
        "object": {
            "id": registered.id,
            "name": name,
            "color": registered.color,
        },
        "image": image_b64,
        "image_type": "image/jpeg" if image_b64 else None,
        "seen_at": seen_at.isoformat() if seen_at else None,
        "seen_at_text": when,
        "source": source,
        "cards": cards,
    }


def intro_text(registered):
    """The short spoken line that comes with the cards."""

    return (
        f"Let's try to remember where your {registered.name} is. "
        "Swipe left to go through the cards."
    )
