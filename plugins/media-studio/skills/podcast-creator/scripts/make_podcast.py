#!/usr/bin/env python3
"""Turn a podcast script (JSON) into a finished MP3 plus a timestamped transcript.

Usage:
  python make_podcast.py episode.json -o out/episode.mp3
  python make_podcast.py episode.json -o out/episode.mp3 --engine edge --music none

See ../SKILL.md for the script format.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import audiokit as ak  # noqa: E402


def load_script(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path} is not valid JSON: {e}")
    segs = data.get("segments")
    if not isinstance(segs, list) or not segs:
        raise SystemExit('script needs a non-empty "segments" list')
    speakers = data.setdefault("speakers", {})
    for i, s in enumerate(segs):
        if "text" in s:
            name = s.get("speaker")
            if not name:
                raise SystemExit(f'segment {i} has "text" but no "speaker"')
            speakers.setdefault(name, {})
        elif not ({"pause", "chapter"} & set(s)):
            raise SystemExit(f'segment {i} must have "text", "pause" or "chapter": {s}')
    # give speakers of the same gender different voices; alternate genders when unspecified
    counts = {"female": 0, "male": 0}
    for n, (name, cfg) in enumerate(speakers.items()):
        g = str(cfg.get("gender") or ("female" if n % 2 == 0 else "male")).lower()
        cfg["gender"] = "male" if g.startswith("m") else "female"
        cfg["_index"] = counts[cfg["gender"]]
        counts[cfg["gender"]] += 1
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=Path("episode.mp3"))
    ap.add_argument("--engine", default=None, help="auto | " + " | ".join(ak.ENGINES))
    ap.add_argument("--music", default=None, help='"auto", "none", or an audio file (overrides the script)')
    ap.add_argument("--workdir", type=Path, default=None, help="where intermediate files go")
    a = ap.parse_args()

    ak.need_ffmpeg()
    script = load_script(a.script)
    lang = script.get("language", "en")
    out = a.out.expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = (a.workdir or out.parent / f".{out.stem}_work").resolve()
    work.mkdir(parents=True, exist_ok=True)

    codec = {".mp3": ["-c:a", "libmp3lame", "-b:a", "128k"], ".m4a": ["-c:a", "aac", "-b:a", "128k"],
             ".wav": ["-c:a", "pcm_s16le"]}.get(out.suffix.lower())
    if codec is None:
        raise SystemExit("output must end in .mp3, .m4a or .wav")
    engine = ak.pick_engine(lang, a.engine or script.get("engine", "auto"), work)
    speakers = script["speakers"]

    # 1. synthesize every spoken line (in parallel, cached)
    lines = [(i, s) for i, s in enumerate(script["segments"]) if "text" in s]

    def speak(item):
        i, s = item
        cfg = speakers[s["speaker"]]
        info = ak.synthesize(s["text"], work / f"line{i:04d}.wav", engine=engine, lang=cfg.get("language", lang),
                             voice=cfg.get("voice"), gender=cfg["gender"], index=cfg["_index"],
                             rate=s.get("rate", cfg.get("rate")), cache_dir=work / "_tts_cache")
        return i, info

    ak.log(f"[podcast] synthesizing {len(lines)} lines ...")
    with ThreadPoolExecutor(max_workers=4) as pool:
        infos = dict(pool.map(speak, lines))
    for name, cfg in speakers.items():
        for i, s in lines:
            if s["speaker"] == name:
                cfg["_voice"] = infos[i]["voice"]
                break

    # 2. lay the lines out on a timeline
    music_spec = a.music if a.music is not None else script.get("music", "auto")
    # a path in the script is relative to the script file; one typed as --music to here
    music = ak.resolve_music(music_spec, work, seed=len(script.get("title", "")),
                             base_dir=None if a.music is not None else a.script.resolve().parent)
    lead_in = float(script.get("intro_seconds", 4.0)) if music else 0.4
    outro = float(script.get("outro_seconds", 5.0)) if music else 0.5
    gap_turn = float(script.get("gap", 0.38))     # pause when the speaker changes
    gap_same = gap_turn * 0.7                     # pause between lines of one speaker

    t = lead_in
    placed, entries, chapters = [], [], []
    prev_speaker, pending_pause = None, 0.0
    for i, s in enumerate(script["segments"]):
        if "pause" in s:
            pending_pause += float(s["pause"])
            continue
        if "chapter" in s:
            chapters.append((s["chapter"], None))
            if prev_speaker is not None:      # a breath before a new chapter, not before the first
                pending_pause = max(pending_pause, 0.6)
            continue
        if prev_speaker is None:
            t += pending_pause                # a pause written before the first line counts too
        else:
            t += pending_pause if pending_pause else (gap_turn if s["speaker"] != prev_speaker else gap_same)
        pending_pause = 0.0
        if chapters and chapters[-1][1] is None:
            chapters[-1] = (chapters[-1][0], t)
        dur = infos[i]["duration"]
        placed.append((t, work / f"line{i:04d}.wav"))
        entries.append({"start": round(t, 2), "end": round(t + dur, 2), "speaker": s["speaker"], "text": ak.shown(s["text"])})
        t += dur
        prev_speaker = s["speaker"]
    total = t + outro
    voice_wav = work / "voice.wav"
    ak.build_track(placed, total, voice_wav)

    # 3. mix, master, encode
    title = script.get("title", out.stem)
    meta = ["-metadata", f"title={title}", "-metadata", f"artist={script.get('show', script.get('author', 'Podcast'))}",
            "-metadata", f"album={script.get('show', title)}", "-metadata", "genre=Podcast"]
    ak.log("[podcast] mixing and mastering ...")
    ak.mix_and_master(voice_wav, out, music=music, lead_in=lead_in, outro=outro,
                      bed=bool(script.get("music_bed", False)), extra_out_args=[*codec, *meta])

    # 4. transcript + machine-readable timings
    md = [f"# {title}", ""]
    if script.get("description"):
        md += [script["description"], ""]
    chap_iter = [c for c in chapters if c[1] is not None]
    for e in entries:
        while chap_iter and chap_iter[0][1] <= e["start"] + 0.01:
            md += [f"## {chap_iter.pop(0)[0]}", ""]
        md += [f"**{e['speaker'].title()}** [{ak.fmt_time(e['start'])}]: {e['text']}", ""]
    transcript = out.with_suffix(".transcript.md")
    transcript.write_text("\n".join(md), encoding="utf-8")
    words = sum(len(e["text"].split()) for e in entries)
    summary = {
        "output": str(out), "transcript": str(transcript), "duration_seconds": round(total, 1),
        "duration": ak.fmt_time(total), "engine": engine, "words": words, "lines": len(entries),
        "voices": {n: c.get("_voice") for n, c in speakers.items()},
        "music": str(music_spec) if music else None,
        "chapters": [{"title": c, "start": round(s, 1)} for c, s in chapters if s is not None],
    }
    out.with_suffix(".timings.json").write_text(
        json.dumps({**summary, "lines": entries}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if engine in ("gtts", "espeak"):
        ak.log(f"[podcast] NOTE: the fallback voice engine '{engine}' was used; quality is basic. "
               "Tell the user, and mention that the neural engines need network access or an API key.")


if __name__ == "__main__":
    main()
