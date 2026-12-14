# Contributing to CanonCut

Thanks for helping creators ship AI video that still looks like their
character.

## Development setup

```bash
git clone https://github.com/BensePainter/canoncut.git
cd canoncut
pip install -e .
python -m unittest discover -s tests -v
```

You need Python 3.10+ and ffmpeg/ffprobe on PATH. The end-to-end test
generates its own synthetic clips, so no sample media is required.

## Ground rules

- **Local-first.** No feature may upload user media or require an account.
  Optional integrations (e.g. a vision model) must be opt-in, bring-your-own
  key, and clearly labelled.
- **Measure, don't guess.** Deterministic checks report numbers. Anything
  that needs judgement goes on the contact sheet for a human or a model.
- **Honest limits.** If a threshold is a starting point rather than a
  benchmark, say so in the README and the code.
- Keep the CLI dependency-light: standard library + Pillow + ffmpeg.

## Pull requests

- Add or update tests for behaviour changes.
- Keep commits focused; describe the production problem the change solves.
- By contributing you agree your work is licensed under the MIT License.
