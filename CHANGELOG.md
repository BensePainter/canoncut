# Changelog

## 0.1.0 — unreleased

- `canoncut split-sheet`: split a character reference sheet into one image
  per panel, with configurable grid, names and edge inset.
- `canoncut pack`: build a per-shot evidence pack from a JSON manifest —
  reference beside first/mid/last frames, measured duration/aspect checks,
  frozen- and black-span detection, HTML/Markdown/JSON reports, CI-friendly
  exit codes.
- `canoncut check`: single-clip version of the same measurements.
- Freeze spans that run to the end of a clip are closed at the clip duration
  (ffmpeg emits no `freeze_end` for them).
