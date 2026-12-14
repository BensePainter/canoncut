# CanonCut

**Keep the canon in every cut.** A local-first CLI that helps AI-video
creators catch character drift before it ships: split a character reference
sheet into single panels, then build a per-shot evidence pack that puts the
reference next to the first / middle / last frame of every generated shot.

AI video models redraw the face in every frame. Feeding them a whole
four-view character sheet makes it worse — the face becomes a quarter of the
frame, competing with three other panels, the outfit and the scene. CanonCut
is built around the workflow that actually holds identity:

1. **Split the sheet.** One panel per file, so a shot can be conditioned on a
   single large front face instead of a diluted grid.
2. **Generate the shot** with whatever model you use.
3. **Pack the evidence.** CanonCut measures what can be measured (duration
   against the storyboard, aspect ratio, frozen and black spans) and lays the
   reference beside first/mid/last frames, so a human — or a vision model —
   can judge identity, wardrobe and performance in seconds per shot instead
   of scrubbing every clip.

Everything runs locally through ffmpeg/ffprobe. No uploads, no API keys, no
accounts. Your unreleased footage never leaves your machine.

![Contact sheet example: reference beside first, middle and last frames of a generated shot](docs/assets/contact-sheet-example.jpg)

*One shot from a real three-shot pack: reference, first, middle and last
frame side by side. Identity drift is visible at a glance.*

## Install

Requires Python 3.10+ and ffmpeg (which provides `ffmpeg` and `ffprobe`).

```bash
pip install canoncut        # once published to PyPI
# or from a clone:
pip install .
```

## Usage

### 1. Split a character sheet

```bash
canoncut split-sheet character-sheet.png --grid 2x2 \
  --names front-bust,full-front,side,back --out refs/
```

### 2. Describe the production

`manifest.json` (paths are relative to the manifest):

```json
{
  "title": "My short film",
  "shots": [
    {
      "id": "shot-01",
      "clip": "clips/shot-01.mp4",
      "reference": "refs/front-bust.jpg",
      "expected_duration": 4.0,
      "expected_ratio": "9:16",
      "checks": ["same face as reference", "wardrobe unchanged"],
      "notes": "Rainy cafe, turns to camera at the end"
    }
  ]
}
```

Per-shot options: `duration_tolerance` (seconds, default 0.6),
`allow_freeze` / `allow_black` (for intentional freeze frames or fade-outs),
`require_audio`.

### 3. Build the review pack

```bash
canoncut pack manifest.json --out review/
```

You get:

- `review/report.html` — open in a browser; one card per shot with the
  contact sheet (reference + first/mid/last), measured problems and your
  checklist.
- `review/report.md` — the same, for notes and pull requests.
- `review/report.json` — machine-readable, for agents and CI.
- `review/<shot>-contact.jpg` and `review/frames/` — the evidence images.

Exit code is `2` when any shot fails a measured check, so it can gate a
render pipeline or a CI job (`--no-fail-exit` to disable).

### Quick single-clip check

```bash
canoncut check clips/shot-01.mp4 --expected-duration 4 --ratio 9:16 \
  --reference refs/front-bust.jpg
```

## What it does not do

CanonCut measures signals; it does not judge faces. It will not tell you the
hands look wrong or the actor changed age — that is what the contact sheet is
for. Thresholds are starting points from real productions; tune them per
project in the manifest.

## 中文说明

CanonCut 是给 AI 视频创作者的本地质检工具，解决「人物参考图喂进去、
生成出来却不像」的问题：

1. **切分人物设定图**：四视图整张喂给模型，脸只占四分之一画面，必然漂移。
   先切成单张大图，每镜只用最关键的那张（通常是正面大脸）做参考。
2. **逐镜证据包**：把参考图与每条生成视频的首/中/尾帧拼在一起，并自动
   测量时长是否对上分镜、画幅是否正确、有没有冻帧和黑帧，生成
   HTML/Markdown/JSON 报告。人或视觉模型看一眼接触表就能判断像不像，
   不用逐条拖进度条。
3. **全本地运行**：只依赖 ffmpeg，不上传素材、不需要 API Key。

```bash
canoncut split-sheet 角色设定图.png --grid 2x2 \
  --names 正面半身,全身正面,侧面,背面 --out refs/
canoncut pack manifest.json --out review/
```

## Roadmap

- Join sheets: last frame of shot N beside first frame of shot N+1.
- Optional vision-model review of each contact sheet (bring your own key).
- Batch mode for a folder of takes with a naming convention.
- Windows/macOS packaged builds for creators who do not use Python.

## Contributing

Issues and pull requests are welcome — especially real-world manifests and
clips where the thresholds misjudge. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT — see [LICENSE](LICENSE).
