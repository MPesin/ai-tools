"""audiokit - text-to-speech with automatic engine fallback, plus small audio helpers.

Shared by the podcast-creator and video-creator skills (each keeps its own copy so
the skills stay self-contained). Needs Python 3.9+ and ffmpeg on PATH.

Engines, in the order "auto" tries them:
  elevenlabs  needs ELEVENLABS_API_KEY   (most natural, paid)
  openai      needs OPENAI_API_KEY       (very natural, paid)
  edge        free Microsoft neural voices, 100+ languages (pip: edge-tts)
  gtts        free Google Translate voice, one voice per language (pip: gTTS)
  espeak      offline, robotic (espeak-ng / espeak binary)

Quick test:  python audiokit.py --text "Hello there" --lang en -o hello.wav
List voices: python audiokit.py --list-voices he
"""
from __future__ import annotations

import array
import hashlib
import importlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import wave
from pathlib import Path

RATE = 48000  # every intermediate file is 48 kHz mono 16-bit WAV
ENGINES = ["elevenlabs", "openai", "edge", "gtts", "espeak"]

# Hand-picked defaults: [female voices], [male voices]. Other languages are looked up live.
EDGE_VOICES = {
    "en": (["en-US-AvaNeural", "en-US-EmmaNeural", "en-GB-SoniaNeural"],
           ["en-US-AndrewNeural", "en-US-BrianNeural", "en-GB-RyanNeural"]),
    "he": (["he-IL-HilaNeural"], ["he-IL-AvriNeural"]),
}
OPENAI_VOICES = (["nova", "coral", "shimmer"], ["onyx", "ash", "echo"])
ELEVEN_VOICES = (["21m00Tcm4TlvDq8ikWAM", "EXAVITQu4vr4xnSDxMaL"],   # Rachel, Sarah
                 ["pNInz6obpgDQGcFmaJgB", "onwK4e9ZLuTAKqWW03F9"])   # Adam, Daniel


class TTSError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def need_ffmpeg() -> None:
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is required but was not found on PATH. Install it "
                         "(apt-get install ffmpeg / brew install ffmpeg) and retry.")


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd[:6])} ...\n{p.stderr[-1500:]}")
    return p


_pip_lock = threading.Lock()
_pip_done: dict[str, bool] = {}


def pip_install(pkg: str) -> bool:
    """Install a package once per run. Lines are synthesized on several threads, and each
    one that finds the package missing lands here: the first installs, the rest wait for
    its result instead of starting their own pip."""
    with _pip_lock:
        if pkg not in _pip_done:
            log(f"[audiokit] installing {pkg} ...")
            ok = False
            for extra in ([], ["--break-system-packages"]):
                p = subprocess.run([sys.executable, "-m", "pip", "install", "-q", pkg, *extra],
                                   capture_output=True, text=True)
                if p.returncode == 0:
                    ok = True
                    break
            importlib.invalidate_caches()
            _pip_done[pkg] = ok
        return _pip_done[pkg]


def short_lang(lang: str) -> str:
    return (lang or "en").replace("_", "-").split("-")[0].lower()


# ----------------------------------------------------------------------------- engines

def _edge_module():
    try:
        import edge_tts  # noqa
    except ImportError:
        if not pip_install("edge-tts"):
            raise TTSError("edge-tts is not installed and could not be installed")
        import edge_tts  # noqa
    # edge-tts trusts only certifi's CAs. Behind a TLS-inspecting proxy the proper CA
    # bundle is announced through the standard env vars, so add it (never disable checks).
    try:
        from edge_tts import network
        for var in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
            ca = os.environ.get(var)
            if ca and os.path.exists(ca):
                network.SSL_CTX.load_verify_locations(ca)
                break
    except Exception:
        pass
    return edge_tts


def engine_model(engine: str) -> str | None:
    """The model a paid engine will use (it can be changed through the environment)."""
    if engine == "openai":
        return os.environ.get("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
    if engine == "elevenlabs":
        return os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2")
    return None


def _proxy() -> str | None:
    return os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")


_edge_voice_cache: list | None = None


def edge_list_voices() -> list[dict]:
    global _edge_voice_cache
    if _edge_voice_cache is None:
        import asyncio
        edge_tts = _edge_module()
        _edge_voice_cache = asyncio.run(edge_tts.list_voices(proxy=_proxy()))
    return _edge_voice_cache


def _edge_pick(lang: str, gender: str, index: int) -> str:
    code = short_lang(lang)
    g = 1 if gender == "male" else 0
    if code in EDGE_VOICES and "-" not in (lang or ""):
        pool = EDGE_VOICES[code][g]
        return pool[index % len(pool)]
    try:
        voices = edge_list_voices()
    except Exception as e:
        raise TTSError(f"could not list edge voices: {e}")
    full = (lang or "").replace("_", "-").lower()
    cands = [v for v in voices if v["Locale"].lower() == full] or \
            [v for v in voices if v["Locale"].lower().startswith(code + "-")]
    if not cands:
        raise TTSError(f"edge has no voice for language '{lang}'")
    same = [v for v in cands if v["Gender"].lower() == gender] or cands
    return same[index % len(same)]["ShortName"]


def _edge(text, out, voice, lang, gender, index, rate):
    import asyncio
    edge_tts = _edge_module()
    name = voice or _edge_pick(lang, gender, index)
    kw = {"proxy": _proxy()}
    if rate:
        kw["rate"] = rate
    last = None
    for attempt in range(3):
        try:
            asyncio.run(edge_tts.Communicate(text, name, **kw).save(str(out)))
            if out.exists() and out.stat().st_size > 500:
                return name
            last = "empty audio returned"
        except Exception as e:  # transient network errors are common here
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise TTSError(f"edge failed for voice {name}: {last}")


def _gtts(text, out, voice, lang, gender, index, rate):
    try:
        from gtts import gTTS
    except ImportError:
        if not pip_install("gTTS"):
            raise TTSError("gTTS is not installed and could not be installed")
        from gtts import gTTS
    code = {"he": "iw", "zh": "zh-CN"}.get(short_lang(lang), short_lang(lang))
    try:
        gTTS(text, lang=code).save(str(out))
    except Exception as e:
        raise TTSError(f"gtts failed: {e}")
    return f"gtts-{code}"


def _post_json(url, headers, payload, out):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            out.write_bytes(r.read())
    except Exception as e:
        body = ""
        if hasattr(e, "read"):
            try:
                body = e.read().decode()[:300]
            except Exception:
                pass
        raise TTSError(f"{url.split('/')[2]}: {e} {body}")


def _openai(text, out, voice, lang, gender, index, rate):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise TTSError("OPENAI_API_KEY is not set")
    pool = OPENAI_VOICES[1 if gender == "male" else 0]
    name = voice or pool[index % len(pool)]
    _post_json("https://api.openai.com/v1/audio/speech", {"Authorization": f"Bearer {key}"},
               {"model": engine_model("openai"),
                "voice": name, "input": text, "response_format": "mp3"}, out)
    return name


def _elevenlabs(text, out, voice, lang, gender, index, rate):
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise TTSError("ELEVENLABS_API_KEY is not set")
    pool = ELEVEN_VOICES[1 if gender == "male" else 0]
    vid = voice or pool[index % len(pool)]
    _post_json(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}", {"xi-api-key": key},
               {"text": text, "model_id": engine_model("elevenlabs")}, out)
    return vid


def _espeak(text, out, voice, lang, gender, index, rate):
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        raise TTSError("espeak-ng is not installed")
    name = voice or f"{short_lang(lang)}+{'m3' if gender == 'male' else 'f3'}"
    p = subprocess.run([exe, "-v", name, "-s", "160", "-w", str(out), text],
                       capture_output=True, text=True)
    if p.returncode != 0 or not out.exists():
        raise TTSError(f"espeak failed: {p.stderr[:200]}")
    return name


_FUNCS = {"edge": (_edge, ".mp3"), "gtts": (_gtts, ".mp3"), "openai": (_openai, ".mp3"),
          "elevenlabs": (_elevenlabs, ".mp3"), "espeak": (_espeak, ".wav")}
# Engines with a single voice per language: speakers are told apart by a pitch shift.
_SINGLE_VOICE = {"gtts"}


def available_engines() -> list[str]:
    out = []
    if os.environ.get("ELEVENLABS_API_KEY"):
        out.append("elevenlabs")
    if os.environ.get("OPENAI_API_KEY"):
        out.append("openai")
    out += ["edge", "gtts", "espeak"]
    return out


def pick_engine(lang: str, preferred: str = "auto", workdir: Path | None = None) -> str:
    """Return the first engine that really produces audio for this language.

    One engine is chosen up front and used for the whole production, so the voices
    stay consistent instead of changing halfway through when a request fails.
    """
    need_ffmpeg()
    if preferred and preferred != "auto":
        if preferred not in _FUNCS:
            raise SystemExit(f"unknown engine '{preferred}'. Choose from: auto, {', '.join(ENGINES)}")
        return preferred
    probe = {"he": "שלום", "ar": "مرحبا", "ru": "Привет", "ja": "こんにちは",
             "zh": "你好", "ko": "안녕하세요", "el": "Γειά", "hi": "नमस्ते"}.get(short_lang(lang), "Hello")
    tmp = Path(workdir or ".") / "_probe"
    tmp.mkdir(parents=True, exist_ok=True)
    errors = []
    for eng in available_engines():
        try:
            fn, ext = _FUNCS[eng]
            f = tmp / f"probe{ext}"
            if f.exists():
                f.unlink()
            fn(probe, f, None, lang, "female", 0, None)
            log(f"[audiokit] voice engine: {eng}")
            shutil.rmtree(tmp, ignore_errors=True)
            return eng
        except Exception as e:
            errors.append(f"  {eng}: {e}")
    shutil.rmtree(tmp, ignore_errors=True)
    raise SystemExit("No text-to-speech engine works in this environment:\n" + "\n".join(errors) +
                     "\nFix one of them (network access to the service, an API key, or "
                     "install espeak-ng) and run again.")


_ALT = re.compile(r"\{([^|{}]*)\|([^{}]*)\}")


def spoken(text: str) -> str:
    """"{2 PM|two P M}" -> "two P M": the part the voice says."""
    return _ALT.sub(lambda m: m.group(2), text)


def shown(text: str) -> str:
    """"{2 PM|two P M}" -> "2 PM": the part people read (captions, transcript)."""
    return _ALT.sub(lambda m: m.group(1), text)


_MD_INLINE = [
    (re.compile(r"`([^`\n]+)`"), r"\1"),                                         # `code`
    (re.compile(r"(?<![\w*])(\*{1,3})(?=\S)([^\n]+?)(?<=\S)\1(?![\w*])"), r"\2"),  # *x* **x**
    (re.compile(r"(?<![\w_])(_{1,3})(?=\S)([^\n]+?)(?<=\S)\1(?![\w_])"), r"\2"),    # _x_ __x__
]


def clean_for_speech(text: str) -> str:
    """Strip things a voice would read aloud literally (markdown, URLs, emoji).

    Markdown characters go only where they are markup, so "C#", "snake_case",
    "a * b" and "x > y" stay as written.
    """
    t = re.sub(r"!?\[([^\[\]\n]*)\]\([^()\s]*\)", r"\1", text)   # [text](url) -> text
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"(?<!\w)\[([^\[\]\n]+)\]", r"\1", t)             # [text] -> text
    t = re.sub(r"(?m)^[ \t]*(?:#{1,6}|\*|(?:>[ \t]?)+)[ \t]+", "", t)  # heading, bullet, quote
    for _ in range(3):                                             # nested: **a _b_ c**
        before = t
        for pat, repl in _MD_INLINE:
            t = pat.sub(repl, t)
        if t == before:
            break
    t = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def synthesize(text: str, out_wav: Path, *, engine: str, lang: str = "en", voice: str | None = None,
               gender: str = "female", index: int = 0, rate: str | None = None,
               cache_dir: Path | None = None) -> dict:
    """Speak `text` into a 48 kHz mono WAV with edge silence trimmed. Returns info dict.

    Results are cached by content, so re-running after editing one line only
    re-synthesizes that line.
    """
    text = clean_for_speech(spoken(text))
    if not text:
        raise TTSError("empty text")
    gender = "male" if str(gender).lower().startswith("m") else "female"
    fn, ext = _FUNCS[engine]
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    parts = [engine, lang, voice, gender, index, rate, text]
    if engine_model(engine):          # a different model is a different recording
        parts.append(engine_model(engine))
    key = hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:20]
    cache_dir = Path(cache_dir or out_wav.parent / "_tts_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached, meta = cache_dir / f"{key}.wav", cache_dir / f"{key}.json"
    if not (cached.exists() and meta.exists()):
        tag = uuid.uuid4().hex[:8]  # per-call temp names: two threads may render the same key
        raw = cache_dir / f"{key}.{tag}.raw{ext}"
        used = fn(text, raw, voice, lang, gender, index, rate)
        filters = ["silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.03",
                   "areverse",
                   "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.06",
                   "areverse"]
        if engine in _SINGLE_VOICE and not voice:
            # one voice only: nudge pitch/tempo per speaker so listeners can tell them apart
            shift = {0: 1.0, 1: 0.86, 2: 1.12, 3: 0.93}[index % 4] if gender == "female" else \
                    {0: 0.84, 1: 0.9, 2: 0.78, 3: 0.95}[index % 4]
            if shift != 1.0:
                filters.insert(0, f"asetrate=24000*{shift},aresample={RATE},atempo={min(1/shift * 0.98, 1.3):.3f}")
        if engine in ("gtts", "espeak"):
            filters.insert(0, "atempo=1.12" if engine == "gtts" else "atempo=1.0")
        run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", ",".join(filters),
             "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(tmp_wav := cache_dir / f"{key}.{tag}.wav")])
        raw.unlink(missing_ok=True)
        tmp_meta = cache_dir / f"{key}.{tag}.json"
        tmp_meta.write_text(json.dumps({"voice": used, "engine": engine}))
        tmp_wav.replace(cached)
        tmp_meta.replace(meta)
    shutil.copyfile(cached, out_wav)
    info = json.loads(meta.read_text())
    info["duration"] = wav_duration(out_wav)
    return info


# ----------------------------------------------------------------------------- wav helpers

def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def read_wav(path: Path) -> array.array:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        a = array.array("h")
        a.frombytes(w.readframes(w.getnframes()))
        return a


def write_wav(path: Path, samples: array.array) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())


def silence(seconds: float) -> array.array:
    return array.array("h", bytes(2 * int(max(seconds, 0) * RATE)))


def build_track(items: list[tuple[float, Path]], total: float, out: Path) -> None:
    """Place WAV clips at absolute start times (seconds) on a silent track of length `total`."""
    track = silence(total)
    for start, path in items:
        clip = read_wav(path)
        i = int(start * RATE)
        if i + len(clip) > len(track):
            track.extend(silence((i + len(clip) - len(track)) / RATE + 0.01))
        track[i:i + len(clip)] = clip
    write_wav(out, track)


# ----------------------------------------------------------------------------- music

def make_jingle(out: Path, seconds: float = 9.0, seed: int = 0) -> Path:
    """Synthesize a short, calm, royalty-free music sting (soft pad + plucked arpeggio)."""
    progressions = [
        [(220.00, 261.63, 329.63, 392.00), (174.61, 220.00, 261.63, 349.23),
         (130.81, 196.00, 261.63, 329.63), (196.00, 246.94, 293.66, 392.00)],   # Am7 F C G
        [(146.83, 220.00, 293.66, 369.99), (196.00, 246.94, 293.66, 392.00),
         (164.81, 246.94, 329.63, 392.00), (220.00, 277.18, 329.63, 440.00)],   # D G Em A
        [(130.81, 196.00, 246.94, 329.63), (220.00, 261.63, 329.63, 392.00),
         (174.61, 261.63, 329.63, 440.00), (196.00, 246.94, 293.66, 392.00)],   # Cmaj7 Am7 F G
    ]
    chords = progressions[seed % len(progressions)]
    n = int(seconds * RATE)
    buf = [0.0] * n
    beat = 0.5
    chord_len = beat * 4
    tau = 2 * math.pi
    t_chord = 0.0
    ci = 0
    while t_chord < seconds:
        chord = chords[ci % len(chords)]
        s0, s1 = int(t_chord * RATE), min(n, int((t_chord + chord_len) * RATE))
        # pad: soft sines with slow attack/release
        for f in chord:
            w = tau * f / RATE
            for i in range(s0, s1):
                x = (i - s0) / (s1 - s0)
                env = min(1.0, x * 6) * min(1.0, (1 - x) * 4)
                buf[i] += 0.055 * env * math.sin(w * i)
        # plucked arpeggio: decaying notes an octave up
        order = [0, 2, 1, 3, 2, 1, 3, 2]
        for k, idx in enumerate(order):
            f = chord[idx] * 2
            a0 = int((t_chord + k * beat / 2) * RATE)
            w = tau * f / RATE
            for i in range(a0, min(n, a0 + int(0.9 * RATE))):
                d = (i - a0) / RATE
                e = math.exp(-d * 5.0) * min(1.0, d * 400)
                buf[i] += 0.13 * e * (math.sin(w * (i - a0)) + 0.3 * math.sin(2 * w * (i - a0)))
        t_chord += chord_len
        ci += 1
    peak = max(abs(v) for v in buf) or 1.0
    scale = 0.7 * 32767 / peak
    write_wav(out, array.array("h", (int(v * scale) for v in buf)))
    return out


def mix_and_master(voice_wav: Path, out: Path, *, music: Path | None = None, lead_in: float = 0.0,
                   outro: float = 0.0, bed: bool = False, bed_volume: float = 0.07,
                   intro_volume: float = 0.4, extra_out_args: list[str] | None = None) -> None:
    """Mix a voice track with optional intro/outro/bed music and normalize loudness.

    The voice track must already contain `lead_in` seconds of silence at the start and
    `outro` seconds at the end; the music fills those and fades under the speech.
    Loudness is normalized to about -16 LUFS, the usual podcast/web-video target.
    """
    total = wav_duration(voice_wav)
    inputs = ["-i", str(voice_wav)]
    count = 1  # number of ffmpeg inputs so far
    chains = ["[0:a]aformat=channel_layouts=stereo[v]"]
    mix = ["[v]"]
    if music:
        fmt = f"aformat=sample_rates={RATE}:channel_layouts=stereo"
        if lead_in > 0:
            n, count = count, count + 1
            inputs += ["-stream_loop", "-1", "-i", str(music)]
            dur = lead_in + 3.0
            chains.append(f"[{n}:a]{fmt},atrim=0:{dur:.2f},volume={intro_volume},"
                          f"afade=t=in:d=0.3,afade=t=out:st={max(lead_in - 0.6, 0):.2f}:d=3.6[intro]")
            mix.append("[intro]")
        if outro > 0:
            n, count = count, count + 1
            inputs += ["-stream_loop", "-1", "-i", str(music)]
            dur = outro + 1.5
            start_ms = int(max(total - dur, 0) * 1000)
            chains.append(f"[{n}:a]{fmt},atrim=0:{dur:.2f},volume={intro_volume},"
                          f"afade=t=in:d=1.5,afade=t=out:st={dur - min(3.0, dur * 0.6):.2f}:d={min(3.0, dur * 0.6):.2f},"
                          f"adelay={start_ms}:all=1[outro]")
            mix.append("[outro]")
        if bed:
            n, count = count, count + 1
            inputs += ["-stream_loop", "-1", "-i", str(music)]
            chains.append(f"[{n}:a]{fmt},atrim=0:{total:.2f},volume={bed_volume},"
                          f"afade=t=in:d=1,afade=t=out:st={max(total - 2.5, 0):.2f}:d=2.5[bed]")
            mix.append("[bed]")
    chains.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,"
                  f"loudnorm=I=-16:TP=-1.5:LRA=11,aresample={RATE}[out]")
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chains),
           "-map", "[out]", "-t", f"{total:.2f}", *(extra_out_args or []), str(out)]
    run(cmd)


def resolve_path(ref, base_dir: Path | None = None) -> Path:
    """A path written in a script/storyboard file is relative to that file's folder.

    Absolute paths are returned as they are. A relative path that is not beside the
    file but does exist in the current folder is taken from there.
    """
    p = Path(str(ref)).expanduser()
    if p.is_absolute() or base_dir is None:
        return p
    beside = Path(base_dir) / p
    return p if (not beside.exists() and p.exists()) else beside


def resolve_music(spec, workdir: Path, seed: int = 0, base_dir: Path | None = None) -> Path | None:
    """"auto" -> generated jingle; a path -> that file; None/"none"/False -> no music.

    `base_dir` is the folder of the script/storyboard the path was written in (see
    resolve_path); leave it out for a path typed on the command line.
    """
    if not spec or str(spec).lower() in ("none", "false", "off"):
        return None
    if str(spec).lower() == "auto":
        out = Path(workdir) / f"jingle{seed}.wav"
        try:                                  # same seed, same sound: reuse the last render
            if abs(wav_duration(out) - 9.0) < 0.01:
                return out
        except Exception:
            pass
        tmp = out.with_name(f"{out.stem}.{uuid.uuid4().hex[:8]}.tmp.wav")
        make_jingle(tmp, seed=seed)
        tmp.replace(out)
        return out
    p = resolve_path(spec, base_dir)
    if not p.exists():
        raise SystemExit(f"music file not found: {p}")
    return p


def fmt_time(t: float, srt: bool = False) -> str:
    t = max(t, 0)
    if srt:
        sec, ms = divmod(round(t * 1000), 1000)
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    t = round(t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{int(s):02d}" if h else f"{int(m)}:{int(s):02d}"


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Speak one piece of text, or list voices.")
    ap.add_argument("--text")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--voice")
    ap.add_argument("--gender", default="female")
    ap.add_argument("--engine", default="auto")
    ap.add_argument("-o", "--out", default="speech.wav")
    ap.add_argument("--list-voices", metavar="LANG", help="list free edge voices for a language code")
    a = ap.parse_args()
    if a.list_voices:
        code = short_lang(a.list_voices)
        for v in edge_list_voices():
            if v["Locale"].lower().startswith(code + "-"):
                print(f'{v["ShortName"]:38s} {v["Gender"]:7s} {v["Locale"]}')
    elif a.text:
        eng = pick_engine(a.lang, a.engine, Path(a.out).parent)
        print(synthesize(a.text, Path(a.out), engine=eng, lang=a.lang, voice=a.voice, gender=a.gender))
    else:
        ap.print_help()
