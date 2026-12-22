import os
import base64
import io
import re
import threading
import traceback
import requests

from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from dotenv import load_dotenv


# ---------------- CONFIG ----------------
load_dotenv()

# Put your key in a .env file:  POLLINATIONS_API_KEY=sk_xxxxx
API_KEY = "sk_sbeS2w5nJGHbQ1cRI5QPJxZQZSdVXFeQ"

# Dedicated text-to-speech endpoint (reads the text, does NOT reply to it)
API_URL = "https://gen.pollinations.ai/v1/audio/speech"
TTS_MODEL = "tts-1"

VOICE = "nova"
# Other voices:
# alloy, echo, fable, onyx, shimmer, coral,
# verse, ballad, ash, sage

SPEED = 0.9  # 0.25 - 4.0 ; slightly slower is easier for elderly listeners

OUTPUT_FORMAT = "mp3"  # "mp3" or "wav"
AUDIO_MIME = "audio/mpeg" if OUTPUT_FORMAT == "mp3" else "audio/wav"

MAX_CHUNK_CHARS = 220
MAX_PARALLEL = 4

CACHE_SIZE = 128

REQUEST_TIMEOUT = 90

# ----------------------------------------

tts_ready = False


# ----------------------------------------------------------
# Persistent HTTP Session
# ----------------------------------------------------------

_session = requests.Session()

_session.headers.update({
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json"
})


# ----------------------------------------------------------
# Cache
# ----------------------------------------------------------

_cache = OrderedDict()
_cache_lock = threading.Lock()


def _cache_get(key):

    with _cache_lock:

        if key in _cache:

            _cache.move_to_end(key)

            return _cache[key]

    return None


def _cache_set(key, value):

    with _cache_lock:

        _cache[key] = value

        _cache.move_to_end(key)

        while len(_cache) > CACHE_SIZE:

            _cache.popitem(last=False)


# ----------------------------------------------------------
# Text Splitting
# ----------------------------------------------------------

def _split_text(text):

    sentences = re.split(
        r"(?<=[.!?])\s+",
        text.strip()
    )

    chunks = []
    current = ""

    for sentence in sentences:

        if not sentence:
            continue

        if (
            current
            and len(current) + 1 + len(sentence) > MAX_CHUNK_CHARS
        ):

            chunks.append(current)

            current = sentence

        else:

            current = f"{current} {sentence}".strip()

    if current:
        chunks.append(current)

    return chunks


# ----------------------------------------------------------
# API AUDIO GENERATION
# ----------------------------------------------------------

def _synthesize_chunk(text):

    payload = {
        "model": TTS_MODEL,
        "input": text,
        "voice": VOICE,
        "response_format": "mp3",
        "speed": SPEED,
    }

    response = None

    for attempt in range(2):

        try:

            response = _session.post(
                API_URL,
                json=payload,
                timeout=REQUEST_TIMEOUT
            )

            response.raise_for_status()

            # The speech endpoint returns raw MP3 bytes
            audio_bytes = response.content

            if audio_bytes:

                return audio_bytes

            raise ValueError("Empty audio response.")

        except Exception as e:

            print(
                f"TTS API ERROR (attempt {attempt + 1}):",
                str(e)
            )

            if attempt == 1:

                if response is not None:

                    print("API RESPONSE:", response.text[:500])

                raise

    return b""


# ----------------------------------------------------------
# PARALLEL SYNTHESIS
# ----------------------------------------------------------

def _synthesize_all(chunks):

    if len(chunks) == 1:

        return _synthesize_chunk(chunks[0])

    print(
        f"TTS: Generating {len(chunks)} chunks "
        f"using {MAX_PARALLEL} workers."
    )

    with ThreadPoolExecutor(
        max_workers=MAX_PARALLEL
    ) as executor:

        # executor.map preserves original chunk order
        results = list(
            executor.map(_synthesize_chunk, chunks)
        )

    return b"".join(results)


# ----------------------------------------------------------
# PUBLIC API
# ----------------------------------------------------------

def load_tts_model():

    global tts_ready

    try:

        print("\n========== LOADING POLLINATIONS TTS ==========")

        if not API_KEY:

            print("TTS ERROR: POLLINATIONS_API_KEY is missing.")

            tts_ready = False

            return False

        # Test API connection and voice generation
        print("Testing TTS API...")
        print("Voice:", VOICE)

        test_audio = _synthesize_chunk("Kumusta.")

        if not test_audio:

            print("TTS ERROR: API returned empty audio.")

            tts_ready = False

            return False

        tts_ready = True

        print("TTS READY!")
        print("Voice:", VOICE)
        print("Format:", OUTPUT_FORMAT)
        print("==============================================\n")

        return True

    except Exception:

        print("FAILED TO LOAD TTS:")

        traceback.print_exc()

        tts_ready = False

        return False


# ----------------------------------------------------------
# AUDIO GENERATION
# ----------------------------------------------------------

def generate_audio(text):

    try:

        if not text or not text.strip():

            print("TTS ERROR: Text is empty.")

            return None

        if not tts_ready:

            print("TTS ERROR: TTS is not ready.")

            return None

        text = text.strip()

        cache_key = (
            VOICE,
            OUTPUT_FORMAT,
            text
        )

        # Check cache
        cached = _cache_get(cache_key)

        if cached:

            print("TTS: Cache hit!")

            return cached

        # Split text
        chunks = _split_text(text)

        print(f"TTS: {len(chunks)} chunk(s)")

        # Generate audio
        audio_bytes = _synthesize_all(chunks)

        if not audio_bytes:

            print("TTS ERROR: Generated audio is empty.")

            return None

        # Convert MP3 to WAV if requested
        if OUTPUT_FORMAT == "wav":

            from pydub import AudioSegment

            segment = AudioSegment.from_file(
                io.BytesIO(audio_bytes),
                format="mp3"
            )

            wav_buffer = io.BytesIO()

            segment.export(
                wav_buffer,
                format="wav"
            )

            audio_bytes = wav_buffer.getvalue()

        # Encode Base64
        audio_base64 = base64.b64encode(
            audio_bytes
        ).decode("utf-8")

        # Save cache
        _cache_set(cache_key, audio_base64)

        print(
            "TTS SUCCESS! Bytes:",
            len(audio_bytes)
        )

        return audio_base64

    except Exception:

        print("TTS GENERATION FAILED:")

        traceback.print_exc()

        return None