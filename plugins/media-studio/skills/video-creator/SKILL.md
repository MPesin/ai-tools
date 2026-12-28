---
name: video-creator
description: Create a finished video file (MP4) from a topic, script, article, document or data - narrated explainer videos, slide-style presentations with voice-over, social clips for Reels/Shorts/TikTok (vertical), promo and summary videos, with designed slides, text-to-speech narration, burned-in captions, photo backgrounds and optional music. Use this skill whenever the user asks to make, generate or produce a video, an explainer, a narrated slideshow, a video summary of a document, a clip for social media, or wants to "turn this into a video", in any language (including Hebrew and other right-to-left languages), even when they don't say how it should be made. Also covers editing existing footage with ffmpeg (trim, join, resize, subtitles).
---

# Video creator

Produce a real MP4. The bundled script turns a storyboard (a JSON file you write) into a
video: it designs the slides, voices the narration, times everything to the audio, burns in
captions, and encodes. Your job is the creative part - the story, the words on screen, the
words spoken - and then checking the result with your own eyes.

This skill makes motion-graphics style videos: slides, text, stats, quotes, photos with a
slow zoom, charts. It does not generate filmed footage or AI video clips. If the user wants
to edit footage they already have, or needs animation beyond slides, read
`references/other-video-work.md`.

## Workflow

1. **Settle the brief.** You need: topic or source material, language, length, and where it
   will be shown (that decides the shape: `landscape` 16:9 for YouTube/presentations,
   `portrait` 9:16 for Reels/Shorts/TikTok/Stories, `square` for feeds). Use whatever the user specified;
   for anything they left open, don't interrogate them - default to 45-90 seconds,
   landscape, in the language they wrote in, and say what you chose.
2. **Get the facts right** before writing. Use the user's material; research anything you
   are unsure of. Never invent statistics or quotes - they will be on screen in large type.
3. **Write the storyboard** (format below) as a JSON file in the user's working folder,
   next to any images it uses.
4. **Preview the slides** - fast, no audio:
   ```bash
   python "${CLAUDE_SKILL_DIR}/scripts/make_video.py" storyboard.json --preview out/preview.png
   ```
   Then **look at the preview image** (read the PNG). It shows each scene's final state with
   its longest caption. Check every slide: text overflowing or too small, awkward line
   breaks, a caption crowding content, wrong text direction, an image cropped badly. Fix
   the storyboard and preview again until it looks right - you cannot judge a video you
   have not seen, and this is the cheap moment to catch problems.
5. **Render:**
   ```bash
   python "${CLAUDE_SKILL_DIR}/scripts/make_video.py" storyboard.json -o out/video.mp4
   ```
   Usually faster than real time. It writes `video.mp4`, `video.srt` (subtitles) and
   `video.poster.png` (a caption-free thumbnail), and prints a JSON summary including when
   each scene starts. For videos of several minutes, `--draft` gives a quick half-size
   run-through first.
6. **Check and deliver.** Compare the duration with the target (within about 15%; otherwise
   trim or extend the narration). Pull two or three frames out of the finished file and
   look at them, since captions and bullet builds change during a scene:
   `ffmpeg -ss 12 -i out/video.mp4 -frames:v 1 frame.png`. Note which voice engine was used
   (if it fell back to `gtts`/`espeak`, tell the user the voice is basic and why). Deliver
   the MP4 with the duration, and mention the `.srt` and poster. Offer adjustments. The
   render leaves a hidden cache folder (`.video_work/`) beside the output; it makes
   re-renders fast and can be deleted once the user is happy.

## Storyboard format

```json
{
  "title": "Why Octopuses Are Weird",
  "language": "en",
  "format": "landscape",
  "theme": "midnight",
  "voice": {"gender": "female"},
  "captions": true,
  "music": "auto",
  "scenes": [
    {"type": "title", "kicker": "Two minute deep dive", "title": "Why Octopuses Are Weird",
     "subtitle": "Three hearts, nine brains, zero bones",
     "narration": "Octopuses might be the strangest animals on Earth. Here is why."},

    {"type": "bullets", "title": "A body like no other",
     "bullets": ["Three hearts pump blue blood", "Nine brains: one in each arm", "No bones at all"],
     "narration": ["Start with the body.",
                   "An octopus has three hearts, pumping blue blood.",
                   "It has nine brains, with a small one in every arm.",
                   "And it has no bones, so it can squeeze through tiny gaps."]},

    {"type": "stat", "title": "Neurons in the arms", "value": "2/3",
     "label": "of an octopus's neurons live outside its head",
     "narration": "About two thirds of its neurons are in the arms, not the head."},

    {"type": "image", "image": "reef.jpg", "title": "Masters of disguise",
     "narration": "They change colour and texture in a fraction of a second."},

    {"type": "quote", "text": "The closest we will come to meeting an intelligent alien.",
     "attribution": "Peter Godfrey-Smith", "background": "reef.jpg",
     "narration": "One philosopher calls it the closest we will come to meeting an alien."},

    {"type": "title", "title": "Thanks for watching", "duration": 2.5}
  ]
}
```

**Top level**
- `format`: `landscape` (1920x1080), `portrait` (1080x1920) or `square` (1080x1080).
- `theme`: `midnight` (dark navy/teal), `slate` (dark grey/blue), `forest` (dark green/gold),
  `sunset` (purple-pink/yellow), `paper` (light cream/red). Or your own colours:
  `{"bg": "#101418", "bg2": "#1d2630", "fg": "#ffffff", "muted": "#9aa7b4", "accent": "#ff7a59"}`
  - use this to match a brand.
- `voice`: `{"gender": "female" | "male"}`, optionally with `"voice"` (an engine-specific
  voice name) and `"rate"` (e.g. `"+8%"`). A single scene can override it with its own `voice`.
- `captions`: burn the narration in as subtitles (default `true`; keep it on for social
  video, where most people watch muted). A `.srt` file is written either way.
- `music`: `"auto"` (a quiet generated, royalty-free bed), a path to the user's audio file,
  or omit for none. `music_volume` (default 0.07) sets its level under the voice.
- `font`: path to a .ttf/.otf to use instead of the bundled one.
- Paths in the storyboard (`music`, `font`, images) are relative to the storyboard file.

**Scene types** - every scene may have `narration`, or a `duration` in seconds if silent
- `title` - opening, closing, big statements: `title`, optional `kicker`, `subtitle`.
- `section` - chapter divider: same fields, slightly smaller.
- `bullets` - `title` + `bullets` (2-4 short ones). Bullets appear one at a time.
- `text` - `title` + a short paragraph in `text`.
- `stat` - one big number: `value`, `label`, optional `title` (shown small, above the number).
- `quote` - `text`, optional `attribution`.
- `image` - a picture filling the frame with a slow zoom: `image` (path, relative to the
  storyboard file), optional `title` label. Use `"fit": "contain"` for charts, screenshots
  and diagrams that must not be cropped: the picture is fitted, whole and still, into the
  area above the captions.
- Any text scene can take `"background": "photo.jpg"`: the photo is darkened behind the text.

**Layout.** Titles, stats and quotes are centred; bullets and text sit under a heading. The
bottom of the frame is kept clear on purpose - captions go there, and in `portrait` the
lowest strip is left empty because Reels, Shorts and TikTok cover it with their own buttons.

**Narration and timing.** Each scene lasts as long as its narration. `narration` can be one
string, or a list of passages. For a `bullets` scene, give one passage per bullet - optionally
preceded by an introductory passage - and each bullet appears exactly as its passage starts.
With a single string the bullets are spread evenly across it.

## Writing a good storyboard

- **Length:** narration runs about 150 words a minute including the pauses between scenes
  (Hebrew about 120), so 60 seconds is about 150 words. Budget before you write; the
  preview prints an estimated duration.
- **One idea per scene, 4-10 seconds each.** A scene that sits for 20 seconds feels frozen;
  split it. Vary the scene types - a run of five bullet slides is a slideshow, not a video.
- **The screen and the voice do different jobs.** On screen: a few words - the headline,
  the number, the key phrase. In the narration: the full sentence that explains it. Don't
  put the narration text on the slide; captions already show it.
- **Keep on-screen text short.** Titles up to about 6 words, bullets up to about 8 words,
  three bullets is better than five. Text shrinks automatically to fit, which makes long
  text small and hard to read - especially in `portrait`, where lines hold about 20 characters.
- **Hook in the first 3 seconds:** open with the surprising claim or the question, not
  "In this video we will...". End with a clear takeaway or call to action.
- **Write narration for the ear:** short sentences, plain words, round numbers. No emoji,
  URLs or markdown in narration or slide text (emoji do not render in the slide font).
  The narration is also the caption text, so write it the way it should be read on screen
  ("2 pm", "65 degrees" - the voices read ordinary numbers and times correctly). Only when a
  word really is mispronounced, write `{shown|spoken}`: `{Nguyen|Win}` shows "Nguyen" in
  the captions and says "Win".
- **Avoid echoing the slide in the narration word for word** on short recap slides, or the
  caption repeats the bullet directly above it; say it a different way.
- **Images:** use files the user provides, or create your own - a chart, a diagram, a
  screenshot. Do not use images you have no right to use, and do not present a generated
  picture as a real photo.
- **Charts** (matplotlib; `pip install matplotlib` if missing) go in an `image` scene with
  `"fit": "contain"`. The preview prints `contain_image_box`, the width and height in
  pixels the picture is fitted into (about 1690x780 in landscape, 970x1250 in portrait,
  with captions on) - make the figure that shape. Save it with a transparent background
  (`savefig(..., transparent=True)`) so the slide's own background shows through, and
  colour the text and lines to suit the theme: light (`#F5F7FF`) on the dark themes, dark
  (`#1F2430`) on `paper`, with the theme's accent for the key series (midnight `#5EEAD4`,
  slate `#7CC4FF`, forest `#F2C14E`, sunset `#FFD166`, paper `#E4572E`). A chart is read
  from a phone at arm's length: few elements, thick lines, and no text smaller than about
  1/30 of the figure height. Keep chart scenes short (4-7 seconds); they do not move.
- **Right-to-left languages** (Hebrew, Arabic...) are laid out right-to-left automatically
  from `language`. For unvowelled Hebrew the voice guesses pronunciation: rephrase
  ambiguous words or add niqqud to that word in the narration only.

## Voices

The script tries text-to-speech engines in order and uses the first that works:
`elevenlabs` (needs `ELEVENLABS_API_KEY`), `openai` (needs `OPENAI_API_KEY`), `edge` (free
neural voices in 100+ languages; needs network access to `speech.platform.bing.com`),
`gtts` (basic; needs `translate.google.com`), `espeak` (robotic, offline). Force one with
`--engine edge`. List the free voices for a language with
`python scripts/audiokit.py --list-voices he`. Never ask the user to paste an API key into
the chat. If the user supplies their own recorded voice-over instead, see the reference file.

## Troubleshooting

- **Text too small or overflowing in the preview:** shorten it or split the scene.
- **A caption covers slide content:** the layout reserves the caption area, so this usually
  means an `image` scene with important detail at the bottom - use `"fit": "contain"`.
- **Squares instead of letters:** the text needs a different font. The bundled font
  covers Latin and Hebrew; when the storyboard has any other character (another script, or
  a symbol such as an arrow) the whole video uses a system font found automatically. If
  none fits, pass a font file with `"font"`.
- **"No text-to-speech engine works":** the error lists why each failed, usually a blocked
  network host. Report it rather than retrying.
- **Rendering is slow:** use `--draft` while iterating, then render once at full quality.
- **ffmpeg missing:** it is required (`apt-get install -y ffmpeg` / `brew install ffmpeg`).
