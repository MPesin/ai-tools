---
name: podcast-creator
description: Create a finished podcast episode or any spoken-audio file (MP3) from a topic, notes, an article or a document - write the script, voice it with one or more text-to-speech hosts, add intro/outro music, master the loudness and deliver the audio with a transcript. Use this skill whenever the user asks for a podcast, an audio episode, an audio summary or "audio overview" of a document, a narrated or read-aloud version of text, a voice-over track, a two-host conversation about something, or wants to "turn this into audio" or "make something I can listen to", in any language (including Hebrew), even if they never say the word podcast.
---

# Podcast creator

Produce a real audio file, not just a script. The work has three parts: write a script that
sounds good spoken aloud, run the bundled script to voice and mix it, then check and deliver.

## Workflow

1. **Settle the brief.** You need: topic or source material, language, length, and format
   (solo narration, two-host conversation, interview). If the user gave a topic and nothing
   else, don't interrogate them: default to a two-host conversation of about 3-5 minutes in
   the language they wrote to you in, and say what you chose. Ask only when something is
   truly undecidable (for example, which of several documents to cover).
2. **Get the facts right.** A podcast states things confidently in a human voice, so errors
   are more damaging than in text. Draw on the user's source material; if the topic needs
   facts you are unsure of, research first. Never invent quotes, numbers or sources.
3. **Write the script** as a JSON file (format below), following the writing guidance.
4. **Render it.** `scripts/` is inside this skill's folder, so call the script by its full
   path; keep the script JSON and the output in the user's working folder:
   ```bash
   python <this-skill-folder>/scripts/make_podcast.py episode.json -o output/episode.mp3
   ```
   The script picks a working voice engine, voices each line in parallel, lays the lines out
   with natural pauses, adds music, normalizes loudness to the podcast standard (-16 LUFS)
   and writes `episode.mp3`, `episode.transcript.md` and `episode.timings.json`. It prints a
   JSON summary (duration, engine, voices).
5. **Check the result.** Read the summary: is the duration within about 15% of the target
   (if not, trim or extend the script and re-run)? Which engine was used? If it fell back to `gtts` or `espeak`, tell the user the voices are basic and why
   (see Voices). You cannot listen, so re-read the transcript for anything a voice would
   stumble on. Fix the script and re-run - unchanged lines are cached, so re-runs are fast.
6. **Deliver** the MP3 and the transcript, with the duration, the voices used, chapter start
   times if there are chapters, and an offer to adjust (length, tone, voices, music). The
   render leaves a hidden cache folder (`.episode_work/`) beside the output; it makes
   re-runs fast, and can be deleted once the user is happy.

## Script format

```json
{
  "title": "Why Octopuses Are Weird",
  "show": "Two Minute Deep Dive",
  "language": "en",
  "speakers": {
    "MAYA": {"gender": "female"},
    "TOM":  {"gender": "male"}
  },
  "music": "auto",
  "segments": [
    {"speaker": "MAYA", "text": "Welcome to Two Minute Deep Dive. I'm Maya."},
    {"speaker": "TOM",  "text": "And I'm Tom. Today: octopuses."},
    {"chapter": "The arms"},
    {"speaker": "MAYA", "text": "Here's the strange part."},
    {"pause": 0.8},
    {"speaker": "TOM",  "text": "Go on..."}
  ]
}
```

- `language`: code such as `en`, `he`, `es`, `fr`, `de`, `ar`, or a locale like `en-GB`.
- `speakers`: each needs only a `gender`; a matching voice is chosen automatically and two
  speakers of the same gender get different voices. The key is the speaker's name as it
  appears in the transcript (`MAYA` is shown as "Maya"). Optional overrides: `voice` (a
  voice name that belongs to the engine in use, so only set it together with `--engine`)
  and `rate` (e.g. `"+8%"`, edge engine only).
- `segments`: spoken lines, plus optional `{"pause": seconds}` and `{"chapter": "name"}`
  markers (chapters become headings in the transcript).
- `music`: `"auto"` (a generated, royalty-free intro and outro sting - the default),
  `"none"`, or a path to the user's own audio file. Add `"music_bed": true` to keep the
  music playing quietly under the whole episode.
- `title` and `show` are written into the audio file's tags; `description` goes at the top
  of the transcript.
- Optional: `intro_seconds` (default 4), `outro_seconds` (5), `gap` (pause
  between speakers, default 0.38).

Keep each `text` to a few sentences. Short lines sound more like conversation, and since
each line is cached separately, a small edit only re-voices one line.

## Writing for the ear

The listener cannot re-read, skim, or see formatting. Everything below follows from that.

- **Length:** the voices speak about 165 words a minute in English (Hebrew: about 125),
  and the music adds roughly 9 seconds. So a 2-minute episode is about 300 words and a
  5-minute one about 800. A length the user asks for always wins over the default. Be
  realistic about scope: two minutes holds two or three ideas, not ten.
- **Open with a hook, not a table of contents.** A surprising fact, a question, a short
  story. Introduce the hosts in a sentence, then get to the point within 20 seconds.
- **Talk, don't recite.** Short sentences, contractions, plain words. One idea per sentence.
  Repeat the key point in different words - redundancy that would be padding in text is what
  lets a listener keep up.
- **Make it a real conversation** when there are two hosts: give them different roles (the
  expert and the curious one who asks what the listener is wondering), let them react to
  each other, disagree a little, ask follow-ups. Avoid alternating monologues, and avoid
  empty filler like "Great point!" on every turn - once or twice is human, every line is
  noise.
- **Numbers and names:** round numbers ("almost two thirds", not "64.7 percent"), and
  attach each number to a comparison the listener can picture. Spell out anything a voice
  could misread: write "twenty twenty-six" if you want it said that way, expand rare
  acronyms, and avoid symbols, URLs, emoji and markdown (they are stripped or read literally).
- **Signpost.** "First...", "Here's the surprising part...", "So what does that mean?"
  These replace the headings a reader would have.
- **End deliberately:** a one or two sentence takeaway, then a short sign-off. Don't trail
  off or end on a list.
- **Punctuation is your direction to the voice.** Commas and full stops create pauses;
  a question mark changes intonation; an ellipsis gives a hesitation. Use `{"pause": 0.8}`
  for a beat before a reveal or between sections.

For Hebrew and other languages written without vowels, the voice guesses the pronunciation
of ambiguous words. Where a word could be read two ways, rephrase it or add niqqud to that
word only, and write numbers out in words in the correct gender.

## Voices

`make_podcast.py` tries engines in this order and uses the first that works for the whole
episode (so voices never change halfway):

| Engine | Quality | Needs |
|---|---|---|
| `elevenlabs` | most natural | `ELEVENLABS_API_KEY` in the environment |
| `openai` | very natural | `OPENAI_API_KEY` in the environment |
| `edge` | good neural voices, 100+ languages, free | network access to `speech.platform.bing.com` |
| `gtts` | basic, one voice per language (speakers told apart by pitch) | network access to `translate.google.com` |
| `espeak` | robotic, offline | `espeak-ng` installed |

Force one with `--engine edge`. To browse the free voices for a language:
`python scripts/audiokit.py --list-voices he`. If only a basic engine is available, still
deliver the episode, but say plainly that the voice quality is limited and what would
improve it (network access to the neural voice service, or an API key). Never ask the user
to paste an API key into the chat.

## Troubleshooting

- **"No text-to-speech engine works"**: the error lists why each engine failed - usually a
  blocked network host. Report which host is blocked rather than retrying.
- **Duration far from target**: adjust the word count (about 165 words per minute) and re-run.
- **A word is mispronounced** (the user tells you): write it as `{shown|spoken}` in the
  script, e.g. `{Nguyen|Win}` - the voice says "Win" and the transcript shows "Nguyen".
- **ffmpeg missing**: it is required; install it (`apt-get install -y ffmpeg` or
  `brew install ffmpeg`).
- Output can also be `.m4a` or `.wav` - just change the extension of `-o`.
