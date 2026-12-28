# media-studio

Finished audio and video from a topic, notes or a document. Claude writes the script or the storyboard; the bundled Python scripts voice it, mix it and encode it. The result is a file, an MP3 or an MP4, not a script to record yourself.

```
/plugin install media-studio --marketplace MPesin/ai-tools
```

## Skills

- `/media-studio:podcast-creator` - a podcast episode or any spoken audio: solo narration, a two-host conversation, an audio summary of a document. Writes `episode.mp3`, a transcript with timestamps and a timings file. Intro and outro music, pauses between speakers and loudness at -16 LUFS are handled by the script.
- `/media-studio:video-creator` - a narrated video built from slides: titles, bullets that appear as the voice reaches them, a big number, a quote, a photo with a slow zoom, a chart. Writes `video.mp4`, a `.srt` subtitle file and a poster image. Landscape (1920x1080), portrait (1080x1920) or square. A preview command renders every slide to one image, so the layout is checked before the full render.

Both skills also trigger without the slash command, on requests such as "make a 3-minute podcast about X" or "turn this report into a vertical video".

## Requirements

| Need | For |
|---|---|
| Python 3.9 or later | both skills |
| `ffmpeg` on the PATH | both skills |
| Pillow | video-creator; installed on first run if missing |
| network access to one voice service, or `espeak-ng` | the voices, see below |

## Voices

The scripts try the engines in this order and use the first that works for the whole production, so a voice never changes halfway.

| Engine | Quality | Needs |
|---|---|---|
| `elevenlabs` | most natural | `ELEVENLABS_API_KEY` in the environment |
| `openai` | very natural | `OPENAI_API_KEY` in the environment |
| `edge` | neural voices in 100+ languages, free | network access to `speech.platform.bing.com` |
| `gtts` | basic, one voice per language | network access to `translate.google.com` |
| `espeak` | robotic, offline | `espeak-ng` installed |

`--engine <name>` forces one. `python scripts/audiokit.py --list-voices he` lists the free voices for a language.

## Limits

- The video skill makes slide and motion-graphics videos. It does not generate filmed footage, avatars or AI video clips.
- Emoji do not render on slides.
- The bundled font covers Latin and Hebrew. A storyboard with any other character (another script, or a symbol such as an arrow) uses a system font found through `fc-match`, or a file named in the storyboard's `font` key.
- `music: "auto"` is a short synthesized jingle: royalty-free and plain. A path to your own audio file replaces it.

## Layout

```
skills/podcast-creator/   SKILL.md, scripts/make_podcast.py, scripts/audiokit.py
skills/video-creator/     SKILL.md, scripts/make_video.py, scripts/audiokit.py,
                          references/other-video-work.md, assets/fonts/Heebo.ttf
```

`audiokit.py` (text-to-speech with fallback, WAV helpers, the jingle, the mixdown) is the same file in both skills, so that each skill works when it is copied out on its own. A change to one copy belongs in the other too.

The Heebo font in `skills/video-creator/assets/fonts/` is licensed under the SIL Open Font License 1.1; its `OFL.txt` sits beside it.
