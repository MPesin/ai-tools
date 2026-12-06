# Other kinds of video work

Read this when the request is not a narrated slide/motion-graphics video: editing existing
footage, using a recorded voice-over, adding subtitles to a video, or animation the
storyboard format cannot express.

## Contents
- Editing existing footage with ffmpeg
- Subtitles for an existing video
- Using the user's own recorded voice-over
- Mixing footage with generated scenes
- Animation beyond slides
- What is out of reach

## Editing existing footage with ffmpeg

Inspect first, so you know the resolution, frame rate and duration you are working with:

```bash
ffprobe -v error -show_entries format=duration:stream=codec_name,width,height,r_frame_rate -of default=nw=1 in.mp4
```

Common operations (re-encoding with `libx264`/`aac` keeps results playable everywhere):

```bash
# cut 00:30 to 01:15 (accurate cut: -ss after -i, re-encode)
ffmpeg -i in.mp4 -ss 00:00:30 -to 00:01:15 -c:v libx264 -crf 20 -c:a aac out.mp4

# join clips of differing formats: normalize each, then concatenate
ffmpeg -i a.mp4 -i b.mp4 -filter_complex \
 "[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:-1:-1,fps=30,setsar=1[v0]; \
  [1:v]scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:-1:-1,fps=30,setsar=1[v1]; \
  [v0][0:a][v1][1:a]concat=n=2:v=1:a=1[v][a]" -map "[v]" -map "[a]" -c:v libx264 -crf 20 -c:a aac out.mp4

# landscape to vertical 9:16, centre crop
ffmpeg -i in.mp4 -vf "crop=ih*9/16:ih,scale=1080:1920" -c:v libx264 -crf 20 -c:a copy out.mp4

# landscape to vertical without cropping: blurred copy fills the background
ffmpeg -i in.mp4 -filter_complex \
 "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30[bg]; \
  [0:v]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2" -c:v libx264 -crf 20 -c:a copy out.mp4

# replace or add an audio track; -shortest stops at the shorter one
ffmpeg -i in.mp4 -i voice.mp3 -map 0:v -map 1:a -c:v copy -c:a aac -shortest out.mp4

# speed up 1.5x (video and audio)
ffmpeg -i in.mp4 -filter_complex "[0:v]setpts=PTS/1.5[v];[0:a]atempo=1.5[a]" -map "[v]" -map "[a]" out.mp4

# animated GIF of a section
ffmpeg -ss 5 -t 4 -i in.mp4 -vf "fps=12,scale=640:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" out.gif

# extract a frame to look at (do this to check your work)
ffmpeg -ss 12.5 -i in.mp4 -frames:v 1 frame.png
```

Always extract a frame or two from the result and look at them before delivering.

## Subtitles for an existing video

1. Transcribe with Whisper (`pip install faster-whisper`; the model downloads on first use
   and needs network access). It handles Hebrew and most languages:
   ```python
   from faster_whisper import WhisperModel
   model = WhisperModel("small")            # "medium" or "large-v3" for better accuracy
   segments, info = model.transcribe("in.mp4", language=None)   # None = detect
   ```
   Write the segments out as `.srt` (index, `HH:MM:SS,mmm --> HH:MM:SS,mmm`, text, blank line).
2. Read the transcript and correct names and terms - speech recognition gets these wrong.
3. Burn in (needs ffmpeg built with libass), or deliver the `.srt` alongside:
   ```bash
   ffmpeg -i in.mp4 -vf "subtitles=subs.srt:force_style='FontSize=22,Outline=1,MarginV=40'" -c:a copy out.mp4
   ```
   For right-to-left languages, check a frame: if punctuation lands on the wrong side, the
   libass build lacks bidi support; deliver the `.srt` as a separate file instead.

## Using the user's own recorded voice-over

`make_video.py` times scenes to synthesized narration. With a real recording, build the
video silently and swap the audio:

1. Find the timing of the recording (transcribe it with Whisper as above to get the time
   each passage starts).
2. Write the storyboard with no `narration`, giving each scene a `duration` that matches
   those timings, and `"captions": false`.
3. Render, then replace the audio with the "replace or add an audio track" command above.
4. If captions are wanted, burn in the `.srt` from the transcription.

## Mixing footage with generated scenes

Render the generated part with `make_video.py`, then join it to the footage with the
concatenation command above (it normalizes size and frame rate). Typical use: a generated
title card and closing card around the user's clip.

## Animation beyond slides

- **Charts that move, maths, diagrams that build:** Manim (`pip install manim`; it also
  needs ffmpeg and, for formulas, LaTeX). Write a `Scene` class, render with
  `manim -qh file.py SceneName`. Or animate a matplotlib chart with `FuncAnimation` and
  save it as MP4. Either result can be used inside a storyboard only as separate clips
  joined afterwards with ffmpeg, since `image` scenes take still pictures.
- **Web-style motion graphics:** Remotion (React; `npx create-video@latest`) when the
  project already uses Node and the user wants templated, data-driven videos.
- For both, render at the same size and frame rate as the rest of the video (1920x1080 at
  30 fps by default) so joining does not need to rescale.

## What is out of reach

Photorealistic generated footage, talking avatars and lip-sync need external paid services
(their own API and key). Say so plainly, and offer what can be built here: a motion-graphics
video, or an edit of footage the user supplies.
