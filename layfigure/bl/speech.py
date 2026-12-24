"""Speech and voice-over: text-to-speech from a Parley voice server, and lip sync with the jaw.

The voice comes from a local Parley voice server (``GET /tts?text=…&voice=…``, WAV back), or
from any WAV for a voice-over. Lip sync needs no phoneme aligner: the words are known, so
they are turned into Genesis 9 visemes with spelling rules, and the audio's loudness shows
where speech actually happens; the visemes are spread over the spoken stretches, and the
mouth opens with the loudness. Each frame is then evaluated through the figure's formula
network, so the viseme dials drive the face shapes *and* the jaw bone, and both are keyed.
"""
import hashlib
import json
import math
import os
import re
import urllib.parse
import urllib.request
import wave

import bpy
import numpy as np

from . import runtime
from .common import cache_dir, get_library, meshes_of, prefs

VISEMES = ("AA", "EE", "EH", "ER", "F", "IH", "IY", "K", "L", "M", "OW", "S", "SH", "T", "TH", "UW", "W")
VOWELS = {"AA", "EE", "EH", "ER", "IH", "IY", "OW", "UW"}
LIP_TAG = "layfigure_lipsync"

# -- text -> visemes ------------------------------------------------------------------
# Longest spellings first. Simplified English: good enough for mouth shapes, which merge
# many sounds anyway (b/m/p are one shape, so are t/d/n, s/z...).
_SPELLINGS = [
    ("tch", ["SH"]), ("igh", ["AA", "IY"]), ("ough", ["OW"]), ("augh", ["AA"]), ("eigh", ["EH", "IY"]),
    ("sch", ["S", "K"]), ("tion", ["SH", "AA", "T"]), ("sion", ["SH", "AA", "T"]),
    ("ch", ["SH"]), ("sh", ["SH"]), ("th", ["TH"]), ("ph", ["F"]), ("wh", ["W"]), ("ck", ["K"]),
    ("ng", ["K"]), ("qu", ["K", "W"]), ("gh", []), ("kn", ["T"]), ("wr", ["ER"]), ("mb", ["M"]),
    ("ee", ["IY"]), ("ea", ["IY"]), ("ie", ["IY"]), ("ey", ["IY"]), ("oo", ["UW"]), ("ou", ["AA", "UW"]),
    ("ow", ["OW", "UW"]), ("oi", ["OW", "IY"]), ("oy", ["OW", "IY"]), ("ai", ["EH", "IY"]),
    ("ay", ["EH", "IY"]), ("ei", ["EH", "IY"]), ("au", ["AA"]), ("aw", ["AA"]), ("oa", ["OW"]),
    ("ue", ["UW"]), ("ui", ["UW"]), ("er", ["ER"]), ("ir", ["ER"]), ("ur", ["ER"]), ("ar", ["AA", "ER"]),
    ("or", ["OW", "ER"]),
]
_LETTERS = {
    "a": ["AA"], "e": ["EH"], "i": ["IH"], "o": ["OW"], "u": ["UW"], "y": ["IY"],
    "b": ["M"], "m": ["M"], "p": ["M"], "f": ["F"], "v": ["F"], "t": ["T"], "d": ["T"], "n": ["T"],
    "s": ["S"], "z": ["S"], "c": ["K"], "k": ["K"], "g": ["K"], "q": ["K"], "x": ["K", "S"], "l": ["L"],
    "r": ["ER"], "w": ["W"], "j": ["SH"], "h": [],
}
_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def word_visemes(word):
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return []
    if len(w) > 2 and w.endswith("e") and w[-2] not in "aeiouy":
        w = w[:-1]                                   # silent final e: "make", "time"
    out, i = [], 0
    while i < len(w):
        for spell, vis in _SPELLINGS:
            if w.startswith(spell, i):
                out += vis
                i += len(spell)
                break
        else:
            ch = w[i]
            if ch == "c" and i + 1 < len(w) and w[i + 1] in "eiy":
                out.append("S")                      # soft c: "city", "face"
            elif ch == "y" and i == 0:
                out.append("IY")
            elif ch == "u" and i + 1 < len(w) and w[i + 1] not in "aeiou" and i + 2 >= len(w):
                out.append("AA")                     # "but", "cup"
            else:
                out += _LETTERS.get(ch, [])
            i += 1
    merged = []
    for v in out:                                    # "ll", "ss", "mm" are one shape
        if not merged or merged[-1] != v:
            merged.append(v)
    return merged


def text_visemes(text):
    """``[(viseme, weight)]`` for the whole text; ``None`` marks a pause (punctuation)."""
    seq = []
    for tok in re.findall(r"[A-Za-z']+|\d|[.,;:!?…—-]", text):
        if tok.isdigit():
            tok = _NUMBERS[int(tok)]
        if re.fullmatch(r"[.,;:!?…—-]", tok):
            if seq and seq[-1] is not None:
                seq.append(None)
            continue
        for v in word_visemes(tok):
            seq.append((v, 1.6 if v in VOWELS else 0.8 if v == "M" else 1.0))
    while seq and seq[-1] is None:
        seq.pop()
    return seq


# -- audio ----------------------------------------------------------------------------
def wav_metadata(path):
    """RIFF INFO tags of a WAV (Parley writes source_text / spoken_text / voice ...)."""
    import struct
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return {}
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return {}
    names = {"INAM": "source_text", "ISBJ": "spoken_text", "IART": "voice"}
    pos, out = 12, {}
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"LIST" and body[:4] == b"INFO":
            p = 4
            while p + 8 <= len(body):
                tag, n = body[p:p + 4].decode("ascii", "replace"), struct.unpack("<I", body[p + 4:p + 8])[0]
                value = body[p + 8:p + 8 + n].rstrip(b"\0").decode("utf-8", "replace")
                if tag == "ICMT":
                    try:
                        out.update({k: v for k, v in json.loads(value).items() if isinstance(v, str)})
                    except ValueError:
                        pass
                elif tag in names:
                    out[names[tag]] = value
                p += 8 + n + (n & 1)
        pos += 8 + size + (size & 1)
    return out


WAV_PCM, WAV_FLOAT, WAV_EXTENSIBLE = 1, 3, 0xFFFE


def parse_wav(data):
    """A WAV file's bytes -> (interleaved float32 samples in -1..1, channels, rate). Integer PCM (8/16/24/32-bit),
    IEEE float (32/64-bit) and WAVE_FORMAT_EXTENSIBLE (by its sub-format). Python's wave module reads integer PCM
    only: a float WAV (what many TTS engines and editors write) failed to open. A streamed WAV whose data size was
    never filled in (0 or 0xFFFFFFFF) is read to the end of the file."""
    import struct
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt " and len(body) >= 16:
            tag, ch, rate = struct.unpack_from("<HHI", body, 0)
            bits = struct.unpack_from("<H", body, 14)[0]
            if tag == WAV_EXTENSIBLE and len(body) >= 26:
                tag = struct.unpack_from("<H", body, 24)[0]          # the sub-format GUID starts with the format tag
            fmt = (tag, ch, rate, bits)
        elif cid == b"data":
            raw = data[pos + 8:] if size in (0, 0xFFFFFFFF) or pos + 8 + size > len(data) else body
            break
        pos += 8 + size + (size & 1)                                 # chunks are padded to even sizes
    if fmt is None or raw is None:
        raise ValueError("WAV without a format or data chunk")
    tag, ch, rate, bits = fmt
    width = bits // 8
    raw = raw[:len(raw) - len(raw) % max(width * ch, 1)]
    if tag == WAV_FLOAT and bits in (32, 64):
        a = np.frombuffer(raw, "<f4" if bits == 32 else "<f8").astype(np.float32)
    elif tag == WAV_PCM and width == 1:
        a = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif tag == WAV_PCM and width == 2:
        a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif tag == WAV_PCM and width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        a = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        a = np.where(a >= 1 << 23, a - (1 << 24), a).astype(np.float32) / (1 << 23)
    elif tag == WAV_PCM and width == 4:
        a = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648
    else:
        raise ValueError(f"WAV format {tag} with {bits}-bit samples is not supported")
    return a, max(ch, 1), rate


def read_wav(path):
    """Mono float samples in -1..1 and the sample rate (integer PCM or float WAV, see parse_wav)."""
    with open(path, "rb") as fh:
        a, ch, rate = parse_wav(fh.read())
    return a.reshape(-1, ch).mean(axis=1), rate


def envelope(samples, rate, hop=0.01):
    """RMS loudness every ``hop`` seconds, lightly smoothed."""
    step = max(1, int(rate * hop))
    n = len(samples) // step
    if n == 0:
        return np.zeros(1), hop
    frames = samples[:n * step].reshape(n, step)
    env = np.sqrt((frames ** 2).mean(axis=1))
    k = np.array([0.25, 0.5, 0.25])
    return np.convolve(env, k, mode="same"), hop


def speech_spans(env, hop, min_gap=0.09, min_len=0.05):
    """``[(t0, t1)]`` stretches where someone is speaking."""
    if env.max() <= 0:
        return []
    loud = np.percentile(env[env > 0], 95) if (env > 0).any() else env.max()
    on = env > max(0.12 * loud, 1e-4)
    spans, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            spans.append([start * hop, i * hop])
            start = None
    if start is not None:
        spans.append([start * hop, len(on) * hop])
    merged = []
    for s in spans:
        if merged and s[0] - merged[-1][1] < min_gap:
            merged[-1][1] = s[1]
        else:
            merged.append(s)
    return [(a, b) for a, b in merged if b - a >= min_len]


def schedule(seq, spans):
    """Spread the viseme sequence over the spoken time. Returns ``[(viseme, t0, t1)]``.

    Pauses in the text land on gaps in the audio when the two agree; otherwise the
    visemes simply flow on through the next spoken stretch.
    """
    if not spans or not seq:
        return []
    groups, cur = [], []
    for item in seq:
        if item is None:
            if cur:
                groups.append(cur)
            cur = []
        else:
            cur.append(item)
    if cur:
        groups.append(cur)
    # When the audio has as many stretches as the text has phrases, pair them up.
    if len(groups) == len(spans):
        pairs = list(zip(groups, spans))
    else:
        flat = [x for g in groups for x in g]
        pairs = [(flat, None)]
    out = []
    for items, span in pairs:
        stretches = [span] if span else spans
        total_t = sum(b - a for a, b in stretches)
        total_w = sum(w for _v, w in items)
        if total_t <= 0 or total_w <= 0:
            continue
        acc = 0.0
        for v, w in items:
            t0 = _voiced_to_real(acc / total_w * total_t, stretches)
            acc += w
            t1 = _voiced_to_real(acc / total_w * total_t, stretches)
            out.append((v, t0, t1))
    return out


def _voiced_to_real(t, spans):
    for a, b in spans:
        if t <= b - a:
            return a + t
        t -= b - a
    return spans[-1][1]


def viseme_curves(sched, env, hop, n_frames, fps, lead=0.04, attack=0.05, release=0.09, mouth=1.0):
    """Per viseme, its dial value on every frame (0..n_frames-1 from the clip's start)."""
    times = np.arange(n_frames) / fps + lead
    target = {v: np.zeros(n_frames) for v in VISEMES}
    for v, t0, t1 in sched:
        c, half = (t0 + t1) / 2, max((t1 - t0) * 0.8, 0.045)
        bump = np.clip(1 - np.abs(times - c) / half, 0, 1)
        bump = 0.5 - 0.5 * np.cos(np.pi * bump)            # smooth shoulders
        target[v] = np.maximum(target[v], bump)
    loud = np.percentile(env[env > 0], 95) if (env > 0).any() else 1.0
    idx = np.clip((np.arange(n_frames) / fps / hop).astype(int), 0, len(env) - 1)
    level = np.clip(env[idx] / max(loud, 1e-6), 0, 1)
    level = np.where(level > 0.05, 0.35 + 0.65 * level, level * 7)  # quiet speech still shapes the lips
    dt = 1.0 / fps
    out = {}
    for v, tg in target.items():
        if not tg.any():
            continue
        tg = tg * level * mouth
        cur, vals = 0.0, np.zeros(n_frames)
        for i, g in enumerate(tg):
            tau = attack if g > cur else release
            cur += (g - cur) * (1 - math.exp(-dt / tau))
            vals[i] = cur
        out[v] = vals
    return out


def loudness_curves(env, hop, n_frames, fps, mouth=1.0):
    """No text: open the mouth with the voice (the jaw comes through Vis AA)."""
    loud = np.percentile(env[env > 0], 95) if (env > 0).any() else 1.0
    idx = np.clip((np.arange(n_frames) / fps / hop).astype(int), 0, len(env) - 1)
    g = np.clip(env[idx] / max(loud, 1e-6), 0, 1) * 0.8 * mouth
    dt, cur, vals = 1.0 / fps, 0.0, np.zeros(n_frames)
    for i, x in enumerate(g):
        cur += (x - cur) * (1 - math.exp(-dt / (0.04 if x > cur else 0.08)))
        vals[i] = cur
    return {"AA": vals, "EH": vals * 0.35}


def simplify(values, tolerance=0.01):
    """Ramer-Douglas-Peucker: the frames worth keying so a linear curve stays within tolerance."""
    n = len(values)
    if n <= 2:
        return list(range(n))
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        x = np.arange(a + 1, b)
        line = values[a] + (values[b] - values[a]) * (x - a) / (b - a)
        err = np.abs(values[a + 1:b] - line)
        i = int(err.argmax())
        if err[i] > tolerance:
            m = a + 1 + i
            keep[m] = True
            stack += [(a, m), (m, b)]
    return list(np.nonzero(keep)[0])


# -- Parley voice server ----------------------------------------------------------------
# Parley's voice service: GET /api/voices, and GET /tts (text, voice, language, model, rate, pitch, volume, fx).
def server_url():
    p = prefs()
    url = (p.tts_url if p and p.tts_url else "") or os.environ.get("LAYFIGURE_TTS_URL", "") or "http://localhost:8765"
    return url.rstrip("/")


def _get(path, timeout=10):
    with urllib.request.urlopen(server_url() + path, timeout=timeout) as r:
        return r.read()


def list_voices():
    return json.loads(_get("/api/voices")).get("voices", [])


def synthesize(text, voice="", language="", model="", rate=0, pitch=0.0, volume=100, fx=""):
    """WAV bytes for ``text`` from the Parley voice server (rate -10..10, pitch in semitones, volume 0..100)."""
    q = {"text": text}
    for k, v in (("voice", voice), ("language", language), ("model", model)):
        if v:
            q[k] = v
    if rate:
        q["rate"] = str(int(rate))
    if abs(pitch) >= 0.05:
        q["pitch"] = f"{pitch:.1f}"
    if volume != 100:
        q["volume"] = str(int(volume))
    if fx:
        q["fx"] = fx
    data = _get("/tts?" + urllib.parse.urlencode(q), timeout=300)
    if data[:4] != b"RIFF":
        raise RuntimeError(f"the speech server did not return a WAV ({len(data)} bytes)")
    return data


def louder(data, drive=2.2):
    """A raised voice: bring the line up to full level with a soft clip (no harsh distortion).
    The speech server cannot go above its normal level, so shouting is boosted here."""
    import io
    try:
        x, ch, rate = parse_wav(data)                # any PCM or float WAV
    except ValueError:
        return data
    peak = float(np.abs(x).max()) or 1.0
    y = np.tanh(drive * x / peak) / np.tanh(drive) * 0.97
    out = io.BytesIO()
    with wave.open(out, "wb") as w:                  # written back as 16-bit PCM, which every player reads
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    return out.getvalue()


def audio_folder():
    if bpy.data.filepath:
        d = bpy.path.abspath("//layfigure_audio")
    else:
        d = os.path.join(cache_dir(), "audio")
    os.makedirs(d, exist_ok=True)
    return d


def save_speech(text, voice, data, emotion=""):
    slug = re.sub(r"[^A-Za-z0-9]+", "_", text)[:32].strip("_") or "speech"
    h = hashlib.sha1((voice + "|" + text + "|" + (emotion or "")).encode()).hexdigest()[:8]
    path = os.path.join(audio_folder(), f"{slug}_{h}.wav")
    with open(path, "wb") as f:
        f.write(data)
    return path


# -- emotion -------------------------------------------------------------------------------------
# Emotions built from Genesis 9's face controls (FACS), the way facial-expression research
# describes them: anger lowers and draws the brows together and sneers, happiness raises the
# cheeks and smiles, sadness lifts the inner brows and turns the mouth down, and so on.
# "voice": how the speech server delivers the line (rate -10..10, pitch in semitones,
# volume 0..100); "mouth" / "jaw": how much wider the mouth moves while talking.
EMOTIONS = {
    "ANGRY": {"label": "Angry", "face": {"facs_ctrl_BrowDown": 0.8, "facs_ctrl_BrowSqueeze": 0.7, "facs_ctrl_EyesSquint": 0.3,
                                          "facs_ctrl_NoseSneer": 0.45, "facs_ctrl_NasalFlare": 0.5, "facs_ctrl_MouthUpperUp": 0.25,
                                          "facs_ctrl_MouthFrown": 0.3},
              "voice": {"rate": 1, "pitch": -0.5, "volume": 100}, "mouth": 1.1, "jaw": 1.2},
    "SHOUT": {"label": "Shouting", "face": {"facs_ctrl_BrowDown": 0.9, "facs_ctrl_BrowSqueeze": 0.8, "facs_ctrl_EyeWide": 0.35,
                                            "facs_ctrl_NoseSneer": 0.5, "facs_ctrl_NasalFlare": 0.7, "facs_ctrl_MouthUpperUp": 0.45,
                                            "facs_ctrl_MouthStretch": 0.35, "facs_ctrl_MouthFrown": 0.25},
              "voice": {"rate": 2, "pitch": 1.0, "volume": 100}, "mouth": 1.35, "jaw": 1.7, "loud": True},
    "HAPPY": {"label": "Happy", "face": {"facs_ctrl_MouthSmile": 0.7, "facs_ctrl_CheekSquint": 0.5, "facs_ctrl_EyesSquint": 0.25,
                                          "facs_ctrl_BrowUp": 0.15, "facs_ctrl_MouthDimple": 0.25},
              "voice": {"rate": 1, "pitch": 1.0, "volume": 90}, "mouth": 1.05, "jaw": 1.05},
    "SAD": {"label": "Sad", "face": {"facs_ctrl_BrowInnerUp": 0.8, "facs_ctrl_BrowDown": 0.2, "facs_ctrl_MouthFrown": 0.6,
                                      "facs_ctrl_MouthShrugLower": 0.3, "facs_ctrl_EyesSquint": 0.15, "facs_ctrl_EyeLookUp-Down": -0.2},
            "voice": {"rate": -2, "pitch": -1.0, "volume": 75}, "mouth": 0.8, "jaw": 0.75},
    "SURPRISED": {"label": "Surprised", "face": {"facs_ctrl_BrowUp": 0.9, "facs_ctrl_BrowInnerUp": 0.4, "facs_ctrl_EyeWide": 0.7,
                                                  "facs_bs_JawOpen": 0.12},
                  "voice": {"rate": 1, "pitch": 1.5, "volume": 95}, "mouth": 1.15, "jaw": 1.3},
    "SCARED": {"label": "Scared", "face": {"facs_ctrl_BrowInnerUp": 0.8, "facs_ctrl_BrowUp": 0.4, "facs_ctrl_BrowSqueeze": 0.3,
                                            "facs_ctrl_EyeWide": 0.8, "facs_ctrl_MouthStretch": 0.5},
               "voice": {"rate": 2, "pitch": 1.0, "volume": 85}, "mouth": 1.0, "jaw": 1.0},
    "DISGUSTED": {"label": "Disgusted", "face": {"facs_ctrl_NoseSneer": 0.8, "facs_ctrl_MouthUpperUp": 0.6, "facs_ctrl_BrowDown": 0.4,
                                                  "facs_ctrl_EyesSquint": 0.3, "facs_ctrl_MouthFrown": 0.3},
                  "voice": {"rate": -1, "pitch": -0.5, "volume": 90}, "mouth": 0.9, "jaw": 0.9},
}
LIBRARY_PREFIX = "DIAL:"              # an expression dial from an installed expression pack


def emotion_items(arm):
    """(id, label, description) for the emotion menu: the built-in emotions, then any expression
    dials the figure has from expression packs (groups named like "Expressions")."""
    items = [("NONE", "Neutral", "No emotion: just the words")]
    items += [(k, v["label"], f"{v['label']} face and voice") for k, v in EMOTIONS.items()]
    if arm is not None:
        seen = set()
        for m in arm.layfigure.morphs:
            if m.hidden or "express" not in m.group.lower() or m.name in seen:
                continue
            seen.add(m.name)
            items.append((LIBRARY_PREFIX + m.name, m.label, f"Expression dial from {m.group}"))
    return items


def emotion_settings(arm, emotion, strength=1.0):
    """(face dials {id: value}, voice {rate, pitch, volume}, mouth factor, jaw factor, follows loudness)."""
    if not emotion or emotion == "NONE":
        return {}, {}, 1.0, 1.0, False
    ids = {m.name for m in arm.layfigure.morphs}
    if emotion.startswith(LIBRARY_PREFIX):
        dial = emotion[len(LIBRARY_PREFIX):]
        return ({dial: strength} if dial in ids else {}), {}, 1.0, 1.0, False
    e = EMOTIONS.get(emotion)
    if e is None:
        return {}, {}, 1.0, 1.0, False
    face = {d: v * strength for d, v in e["face"].items() if d in ids}
    blend = lambda x: 1.0 + (x - 1.0) * strength       # noqa: E731 - scale the extra movement too
    return face, dict(e["voice"]), blend(e["mouth"]), blend(e["jaw"]), bool(e.get("loud"))


def emotion_curve(n_frames, fps, env, hop, follow_loudness, ease_in=0.25, ease_out=0.4):
    """0..1 per frame: eases in at the start of the line, out at the end; a shout swells with
    the loud parts of the line."""
    t = np.arange(n_frames) / fps
    total = n_frames / fps
    u_in = np.clip(t / ease_in, 0, 1)
    u_out = np.clip((total - t) / ease_out, 0, 1)
    c = np.minimum(u_in * u_in * (3 - 2 * u_in), u_out * u_out * (3 - 2 * u_out))
    if follow_loudness and len(env) > 1:
        loud = np.percentile(env[env > 0], 95) if (env > 0).any() else 1.0
        idx = np.clip((t / hop).astype(int), 0, len(env) - 1)
        level = np.clip(env[idx] / max(loud, 1e-6), 0, 1)
        smooth = np.convolve(level, np.ones(9) / 9, mode="same")
        c = c * (0.7 + 0.3 * smooth)
    return c


# -- baking ---------------------------------------------------------------------------------
def viseme_dials(arm):
    """Viseme name -> the figure's dial id (Genesis 9 'Vis AA' = facs_ctrl_vAA; Genesis 8 eCTRLv...)."""
    by_label = {m.label.lower(): m.name for m in arm.layfigure.morphs}
    ids = {m.name for m in arm.layfigure.morphs}
    out = {}
    for v in VISEMES:
        hit = by_label.get(f"vis {v.lower()}")
        if hit is None:
            hit = next((c for c in (f"facs_ctrl_v{v}", f"eCTRLv{v}", f"CTRLv{v}", f"v{v}") if c in ids), None)
        if hit:
            out[v] = hit
    return out


def add_sound(scene, path, frame, name):
    se = scene.sequence_editor or scene.sequence_editor_create()
    strips = (se.strips if hasattr(se, "strips") else se.sequences)
    used = {s.channel for s in strips if s.frame_final_start <= frame < s.frame_final_end}
    channel = next(c for c in range(1, 64) if c not in used)
    strip = strips.new_sound(name=name[:60], filepath=path, channel=channel, frame_start=frame)
    strip[LIP_TAG] = True
    scene.sync_mode = "AUDIO_SYNC"
    return strip


def bake(context, arm, wav_path, text="", frame_start=None, mouth=1.0, jaw=1.0, add_audio=True,
         emotion="NONE", emotion_strength=1.0):
    """Key lip sync (face shapes and jaw) for ``wav_path`` from ``frame_start``, with an emotion
    on the face (see EMOTIONS) easing in and out over the line. Returns a report."""
    scene = context.scene
    fps = scene.render.fps / scene.render.fps_base
    start = scene.frame_current if frame_start is None else int(frame_start)
    samples, rate = read_wav(wav_path)
    seconds = len(samples) / max(rate, 1)
    env, hop = envelope(samples, rate)
    n_frames = int(math.ceil(seconds * fps)) + 2
    spans = speech_spans(env, hop)
    # The mouth follows what was actually said: a WAV from Parley carries the spoken rewrite
    # ("9:30" -> "nine thirty"). Use it when no words are given or they are the source.
    meta = wav_metadata(wav_path)
    source = text.strip() or meta.get("source_text", "")
    said = text.strip()
    if meta.get("spoken_text") and (not said or said == meta.get("source_text", "").strip()):
        said = meta["spoken_text"]
    face, _voice, e_mouth, e_jaw, follow = emotion_settings(arm, emotion, emotion_strength)
    mouth, jaw = mouth * e_mouth, jaw * e_jaw
    seq = text_visemes(said) if said else []
    sched = schedule(seq, spans) if seq else []
    curves = viseme_curves(sched, env, hop, n_frames, fps, mouth=mouth) if sched else \
        loudness_curves(env, hop, n_frames, fps, mouth=mouth)
    dials = viseme_dials(arm)
    if not dials:
        raise RuntimeError("this figure has no viseme dials (Genesis 9 'Vis AA' ... or Genesis 8 eCTRLv...)")

    st = runtime.state_for(arm.layfigure.figure_path)
    base_raw = {m.name: m.raw for m in arm.layfigure.morphs if m.raw}
    base_vals, base_bones = st.graph.evaluate(base_raw)
    per_frame = []
    animated, jaw_bones = set(), set()
    feel = emotion_curve(n_frames, fps, env, hop, follow) if face else None
    for i in range(n_frames):
        raw = dict(base_raw)
        if feel is not None:                  # the emotion, through the same formulas as the mouth
            for d, x in face.items():
                raw[d] = raw.get(d, 0.0) + x * float(feel[i])
        for v, vals in curves.items():
            d = dials.get(v)
            if d and vals[i] > 1e-4:
                raw[d] = raw.get(d, 0.0) + float(vals[i])
        vals, bones = st.graph.evaluate(raw)
        per_frame.append((vals, bones))
        for mid, x in vals.items():
            if abs(x - base_vals.get(mid, 0.0)) > 1e-4:
                animated.add(mid)
        for (bone, prop), _ in bones.items():
            if prop.startswith("rotation/") and (bone, prop) not in base_bones:
                jaw_bones.add(bone)
            elif prop.startswith("rotation/") and abs(bones[(bone, prop)][0] - base_bones[(bone, prop)][0]) > 1e-4:
                jaw_bones.add(bone)

    lib = get_library()
    body = runtime.base_mesh(arm)
    keyed = 0
    for obj in meshes_of(arm):
        for mid in sorted(animated):
            kb = runtime._ensure_key(lib, obj, mid, body, st)
            if kb is None:
                continue
            series = np.array([fr[0].get(mid, base_vals.get(mid, 0.0)) for fr in per_frame])
            rest = base_vals.get(mid, 0.0)
            frames = simplify(series, 0.008)
            kb.value = rest
            kb.keyframe_insert("value", frame=start - 1)
            for f in frames:
                kb.value = float(series[f])
                kb.keyframe_insert("value", frame=start + f)
                keyed += 1
            kb.value = rest
            kb.keyframe_insert("value", frame=start + n_frames)
            tagged = set(obj.get(LIP_TAG, []))
            tagged.add(kb.name)
            obj[LIP_TAG] = sorted(tagged)

    # The jaw (and any other bone the visemes turn), in the bone's own DAZ frame.
    from . import pose as _pose
    _st, bone_data = _pose._bone_data(arm)
    jaw_keys = 0
    for bone in sorted(jaw_bones):
        pb = arm.pose.bones.get(bone)
        b = bone_data.get(bone)
        if pb is None or b is None:
            continue
        rest = pb.bone.matrix_local.to_3x3()
        pb.rotation_mode = "QUATERNION"
        q_rest = tuple(pb.rotation_quaternion)

        def q_at(bones):
            rot = [0.0, 0.0, 0.0]
            for k, axis in enumerate("xyz"):
                total, factor = bones.get((bone, f"rotation/{axis}"), (0.0, 1.0))
                base_t = base_bones.get((bone, f"rotation/{axis}"), (0.0, 1.0))[0]
                rot[k] = base_t + (total * factor - base_t) * jaw
            w = _pose.daz_rotation(b, *rot)
            return (rest.transposed() @ w @ rest).to_quaternion()

        series = [q_at(fr[1]) for fr in per_frame]
        angles = np.array([2 * math.degrees(math.acos(max(-1.0, min(1.0, abs(q.w))))) for q in series])
        frames = simplify(angles, 0.25)
        pb.rotation_quaternion = q_rest
        pb.keyframe_insert("rotation_quaternion", frame=start - 1)
        for f in frames:
            pb.rotation_quaternion = series[f]
            pb.keyframe_insert("rotation_quaternion", frame=start + f)
            jaw_keys += 1
        pb.rotation_quaternion = q_rest
        pb.keyframe_insert("rotation_quaternion", frame=start + n_frames)
        tagged = set(arm.get(LIP_TAG, []))
        tagged.add(bone)
        arm[LIP_TAG] = sorted(tagged)

    if add_audio:
        add_sound(scene, wav_path, start, os.path.splitext(os.path.basename(wav_path))[0])
    if scene.frame_end < start + n_frames:
        scene.frame_end = start + n_frames
    clips = json.loads(arm.get("layfigure_speech", "[]"))
    clips.append({"audio": wav_path, "text": source, "spoken": said, "start": start, "frames": n_frames,
                  "emotion": emotion if face else "NONE"})
    arm["layfigure_speech"] = json.dumps(clips)
    return {"emotion": emotion if face else "NONE", "emotion_dials": len(face), "spoken": said, "seconds": round(seconds, 2), "frames": n_frames, "start": start, "visemes": len(sched),
            "spans": len(spans), "shape_keys": len(animated), "keys": keyed, "jaw_bones": sorted(jaw_bones),
            "jaw_keys": jaw_keys, "mode": "text" if sched else "loudness"}


def clear(context, arm):
    """Remove all lip sync keys, the sounds added for them, and the clip list."""
    removed = 0
    for obj in meshes_of(arm):
        keys = obj.data.shape_keys
        names = set(obj.get(LIP_TAG, []))
        if keys and keys.animation_data and keys.animation_data.action:
            act = keys.animation_data.action
            for fc in list(_fcurves(act)):
                m = re.match(r'key_blocks\["(.+)"\]\.value', fc.data_path)
                if m and m.group(1) in names:
                    _remove_fcurve(act, fc)
                    removed += 1
        obj[LIP_TAG] = []
    bones = set(arm.get(LIP_TAG, []))
    if arm.animation_data and arm.animation_data.action:
        act = arm.animation_data.action
        for fc in list(_fcurves(act)):
            m = re.match(r'pose\.bones\["(.+)"\]\.rotation_quaternion', fc.data_path)
            if m and m.group(1) in bones:
                _remove_fcurve(act, fc)
                removed += 1
    for bone in bones:
        pb = arm.pose.bones.get(bone)
        if pb:
            pb.rotation_quaternion = (1, 0, 0, 0)
    arm[LIP_TAG] = []
    se = context.scene.sequence_editor
    if se:
        strips = (se.strips if hasattr(se, "strips") else se.sequences)
        for s in [s for s in strips if s.get(LIP_TAG)]:
            strips.remove(s)
    arm["layfigure_speech"] = "[]"
    return removed


def _fcurves(action):
    """F-curves of an action, on both the classic and the slotted (layered) action API."""
    if hasattr(action, "fcurves") and len(getattr(action, "fcurves", [])):
        return list(action.fcurves)
    out = []
    for layer in getattr(action, "layers", ()):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                out += list(bag.fcurves)
    return out


def _remove_fcurve(action, fc):
    try:
        action.fcurves.remove(fc)
        return
    except (AttributeError, RuntimeError, TypeError):
        pass
    for layer in getattr(action, "layers", ()):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", ()):
                try:
                    bag.fcurves.remove(fc)
                    return
                except (RuntimeError, ReferenceError):
                    continue
