# Changelog

## 0.1.1 — 2026-12-15

- Fix last-frame extraction on AI-generator exports: container duration
  can exceed the final frame's timestamp, so extraction now steps back
  until a frame lands, and normalises limited-range YUV to `yuvj420p`
  before mjpeg encoding. Found by running CanonCut on a real
  three-shot production pack.

## 0.1.0 — 2026-12-15

- `canoncut split-sheet`: split a character reference sheet into one image
  per panel, with configurable grid, names and edge inset.
- `canoncut pack`: build a per-shot evidence pack from a JSON manifest —
  reference beside first/mid/last frames, measured duration/aspect checks,
  frozen- and black-span detection, HTML/Markdown/JSON reports, CI-friendly
  exit codes.
- `canoncut check`: single-clip version of the same measurements.
- Freeze spans that run to the end of a clip are closed at the clip duration
  (ffmpeg emits no `freeze_end` for them).
