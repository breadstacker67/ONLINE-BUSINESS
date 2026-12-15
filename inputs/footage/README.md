Drop video here, one folder per client: `inputs/footage/<client>/`.

**AI-generated scenes (Higgsfield):** Designer writes a copy-paste prompt file per video at
`outputs/designer/<client>-<date>-<video-slug>-higgsfield.md`. Generate each scene in Higgsfield, download it, and save it as

```
inputs/footage/<client>/<video-slug>/scene-01.mp4
inputs/footage/<client>/<video-slug>/scene-02.mp4
...
inputs/footage/<client>/<video-slug>/voiceover.mp3   (optional)
```

On the next cycle Clipper checks every scene is there (and tells you which are missing), joins them into a rough cut,
and Editor adds the HUD, captions, pop-ups and audio.

**Long videos:** put the video (or its transcript as .txt/.srt) straight in `inputs/footage/<client>/`.
Clipper picks the best moments and cuts them with ffmpeg.
