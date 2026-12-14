import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image

from canoncut.core import (
    CanonCutError,
    ShotResult,
    Span,
    build_pack,
    judge,
    load_manifest,
    parse_black_spans,
    parse_freeze_spans,
    parse_ratio,
    split_sheet,
)

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class PureLogicTests(unittest.TestCase):
    def test_parse_ratio(self):
        self.assertAlmostEqual(parse_ratio("9:16"), 0.5625)
        self.assertAlmostEqual(parse_ratio("16:9"), 16 / 9)

    def test_parse_spans(self):
        stderr = (
            "freeze_start: 1.0\nfreeze_end: 2.5 | freeze_duration: 1.5\n"
            "black_start:3.0 black_end:3.4 black_duration:0.4\n"
        )
        self.assertEqual(parse_freeze_spans(stderr), [Span(1.0, 2.5, 1.5)])
        self.assertEqual(parse_black_spans(stderr), [Span(3.0, 3.4, 0.4)])
        # Freeze running to EOF emits no freeze_end (ffmpeg 8 prefix included).
        open_ended = "lavfi.freezedetect.freeze_start: 0\n"
        self.assertEqual(
            parse_freeze_spans(open_ended, duration=2.0), [Span(0.0, 2.0, 2.0)]
        )

    def test_judge_duration_and_ratio_fail(self):
        r = ShotResult(
            id="s1", clip="s1.mp4", duration=10.0, expected_duration=4.0,
            width=1280, height=720, expected_ratio="9:16",
        )
        judge(r, {})
        self.assertEqual(r.verdict, "fail")
        self.assertEqual(len(r.problems), 2)

    def test_judge_freeze_warn_and_allow(self):
        r = ShotResult(
            id="s1", clip="s1.mp4", duration=8.0,
            freeze_spans=[Span(2.0, 3.0, 1.0)],
        )
        judge(r, {})
        self.assertEqual(r.verdict, "warn")
        r2 = ShotResult(
            id="s2", clip="s2.mp4", duration=8.0,
            freeze_spans=[Span(2.0, 3.0, 1.0)],
        )
        judge(r2, {"allow_freeze": True})
        self.assertEqual(r2.verdict, "pass")

    def test_split_sheet_panels(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sheet = Image.new("RGB", (400, 400))
            colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]
            for i, color in enumerate(colors):
                x, y = (i % 2) * 200, (i // 2) * 200
                sheet.paste(color, (x, y, x + 200, y + 200))
            sheet_path = tmp / "sheet.png"
            sheet.save(sheet_path)
            out = split_sheet(
                sheet_path, "2x2",
                ["front-bust", "full-front", "side", "back"],
                tmp / "refs", inset=0.0,
            )
            self.assertEqual(
                [p.name for p in out],
                ["front-bust.jpg", "full-front.jpg", "side.jpg", "back.jpg"],
            )
            with Image.open(out[0]) as panel:
                self.assertEqual(panel.size, (200, 200))
                self.assertGreater(panel.getpixel((100, 100))[0], 200)

    def test_split_sheet_name_count_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            sheet_path = Path(tmp) / "sheet.png"
            Image.new("RGB", (100, 100)).save(sheet_path)
            with self.assertRaises(CanonCutError):
                split_sheet(sheet_path, "2x2", ["only-one"], Path(tmp) / "out")

    def test_manifest_duplicate_ids_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps({"shots": [
                {"id": "a", "clip": "a.mp4"},
                {"id": "a", "clip": "b.mp4"},
            ]}))
            with self.assertRaises(CanonCutError):
                load_manifest(manifest)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe required")
class EndToEndTests(unittest.TestCase):
    def make_clip(self, path: Path, source: str, seconds: float = 2.0):
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", source, "-t", str(seconds), "-pix_fmt", "yuv420p",
             "-y", str(path)],
            check=True,
        )

    def test_pack_moving_and_static(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.make_clip(tmp / "moving.mp4", "testsrc2=size=360x640:rate=24")
            self.make_clip(tmp / "static.mp4", "color=c=red:size=360x640:rate=24")
            Image.new("RGB", (360, 640), (200, 180, 160)).save(tmp / "ref.jpg")
            manifest = tmp / "manifest.json"
            manifest.write_text(json.dumps({
                "title": "Demo",
                "shots": [
                    {"id": "shot-01", "clip": "moving.mp4", "reference": "ref.jpg",
                     "expected_duration": 2.0, "expected_ratio": "9:16",
                     "checks": ["same face as reference"]},
                    {"id": "shot-02", "clip": "static.mp4",
                     "expected_duration": 2.0, "expected_ratio": "9:16"},
                ],
            }))
            results = build_pack(manifest, tmp / "review")
            self.assertEqual(results[0].verdict, "pass")
            self.assertIn(results[1].verdict, ("warn", "fail"))
            for name in ("report.html", "report.md", "report.json",
                         "shot-01-contact.jpg", "shot-02-contact.jpg"):
                self.assertTrue((tmp / "review" / name).exists(), name)
            report = json.loads((tmp / "review" / "report.json").read_text())
            self.assertEqual(report["shots"][0]["id"], "shot-01")


if __name__ == "__main__":
    unittest.main()
