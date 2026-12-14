"""Core measurements and evidence-pack building for CanonCut.

CanonCut deliberately separates two jobs:

* deterministic measurement (duration, aspect ratio, frozen/black spans), and
* visual judgement (is this still the same person?), which stays with a human
  or a vision model looking at the evidence pack this tool builds.

It never uploads media anywhere. Everything runs locally through
ffmpeg/ffprobe and Pillow.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


class CanonCutError(RuntimeError):
    """A user-facing error with a plain-language message."""


@dataclass
class Span:
    start: float
    end: float
    duration: float


@dataclass
class ShotResult:
    id: str
    clip: str
    verdict: str = "pass"  # pass | warn | fail
    duration: float | None = None
    expected_duration: float | None = None
    duration_delta: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    has_audio: bool = False
    expected_ratio: str | None = None
    freeze_spans: list[Span] = field(default_factory=list)
    black_spans: list[Span] = field(default_factory=list)
    frames: list[str] = field(default_factory=list)
    contact_sheet: str | None = None
    reference: str | None = None
    notes: str = ""
    checks: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise CanonCutError(
            f"{name} was not found on PATH. Install ffmpeg (which provides "
            "ffmpeg and ffprobe) and try again."
        )
    return path


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def parse_ratio(text: str) -> float:
    """Parse '9:16' (or '0.5625') into width/height."""
    text = text.strip()
    if ":" in text:
        left, right = text.split(":", 1)
        w, h = float(left), float(right)
        if h == 0:
            raise CanonCutError(f"Invalid aspect ratio: {text!r}")
        return w / h
    value = float(text)
    if value <= 0:
        raise CanonCutError(f"Invalid aspect ratio: {text!r}")
    return value


def probe(clip: Path) -> dict[str, Any]:
    ffprobe = require_tool("ffprobe")
    proc = run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(clip),
        ]
    )
    if proc.returncode != 0:
        raise CanonCutError(f"ffprobe could not read {clip}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise CanonCutError(f"No video stream found in {clip}")
    fps = None
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate")
    if rate:
        try:
            fps = float(Fraction(rate))
        except (ValueError, ZeroDivisionError):
            fps = None
    duration = data.get("format", {}).get("duration") or video.get("duration")
    return {
        "duration": float(duration) if duration else None,
        "width": video.get("width"),
        "height": video.get("height"),
        "fps": fps,
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


_FREEZE_START = re.compile(r"freeze_start:\s*([0-9.]+)")
_FREEZE_END = re.compile(
    r"freeze_end:\s*([0-9.]+)\s*\|\s*freeze_duration:\s*([0-9.]+)"
)
_BLACK = re.compile(
    r"black_start:([0-9.]+)\s+black_end:([0-9.]+)\s+black_duration:([0-9.]+)"
)


def parse_freeze_spans(
    stderr: str, duration: float | None = None
) -> list[Span]:
    starts = [float(m) for m in _FREEZE_START.findall(stderr)]
    ends = [(float(a), float(b)) for a, b in _FREEZE_END.findall(stderr)]
    spans: list[Span] = []
    for i, (end, dur) in enumerate(ends):
        start = starts[i] if i < len(starts) else max(0.0, end - dur)
        spans.append(Span(round(start, 3), round(end, 3), round(dur, 3)))
    # A freeze that runs to the end of the clip never emits freeze_end;
    # close it at the clip duration so a fully static clip is still caught.
    for start in starts[len(ends):]:
        if duration is not None and duration > start:
            spans.append(
                Span(round(start, 3), round(duration, 3), round(duration - start, 3))
            )
    return spans


def parse_black_spans(stderr: str) -> list[Span]:
    return [
        Span(round(float(a), 3), round(float(b), 3), round(float(c), 3))
        for a, b, c in _BLACK.findall(stderr)
    ]


def detect_spans(
    clip: Path, duration: float | None = None
) -> tuple[list[Span], list[Span]]:
    ffmpeg = require_tool("ffmpeg")
    proc = run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(clip),
            "-vf",
            "freezedetect=n=0.003:d=0.5,blackdetect=d=0.1:pic_th=0.98",
            "-an",
            "-f",
            "null",
            "-",
        ]
    )
    return parse_freeze_spans(proc.stderr, duration), parse_black_spans(proc.stderr)


def extract_frame(clip: Path, at: float, out: Path) -> Path:
    ffmpeg = require_tool("ffmpeg")
    out.parent.mkdir(parents=True, exist_ok=True)
    # Container duration can exceed the last video frame's timestamp
    # (common in AI-generator exports), so seeking to duration-0.05 may
    # land past the final frame and write nothing. Step back until a
    # frame actually lands.
    last_err = ""
    for back in (0.0, 0.25, 0.5, 1.0, 2.0):
        t = max(0.0, at - back)
        proc = run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{t:.3f}",
                "-i",
                str(clip),
                "-frames:v",
                "1",
                # Limited-range YUV sources (common from AI video tools)
                # make the mjpeg encoder refuse frames; normalise first.
                "-vf",
                "format=yuvj420p",
                "-q:v",
                "3",
                "-y",
                str(out),
            ]
        )
        if proc.returncode == 0 and out.exists() and out.stat().st_size > 0:
            return out
        last_err = proc.stderr.strip()
        if t == 0.0:
            break
    raise CanonCutError(
        f"Could not extract frame at {at:.2f}s from {clip}: {last_err}"
    )


def frame_times(duration: float) -> list[tuple[str, float]]:
    if duration <= 0:
        return [("first", 0.0)]
    first = min(0.05, duration / 4)
    last = max(first, duration - 0.05)
    return [("first", first), ("mid", duration / 2), ("last", last)]


def make_contact_sheet(
    items: list[tuple[str, Path]], out: Path, height: int = 480
) -> Path:
    """Lay labelled images side by side at a common height."""
    if not items:
        raise CanonCutError("Nothing to put on a contact sheet.")
    label_h = 28
    panels: list[tuple[str, Image.Image]] = []
    for label, path in items:
        with Image.open(path) as img:
            img = img.convert("RGB")
            scale = height / img.height
            img = img.resize((max(1, round(img.width * scale)), height))
            panels.append((label, img.copy()))
    width = sum(p.width for _, p in panels) + 8 * (len(panels) + 1)
    sheet = Image.new("RGB", (width, height + label_h + 16), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    x = 8
    for label, panel in panels:
        sheet.paste(panel, (x, 8))
        draw.text((x + 4, height + 12), label, fill=(240, 240, 240))
        x += panel.width + 8
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return out


def split_sheet(
    sheet_path: Path,
    grid: str,
    names: list[str] | None,
    out_dir: Path,
    inset: float = 0.02,
) -> list[Path]:
    """Split a character reference sheet into one image per panel.

    Feeding a whole four-view sheet to a video model dilutes the face to a
    quarter of the frame. Split it first, then condition each shot on the
    single panel that matters (usually a large front face).
    """
    m = re.fullmatch(r"(\d+)x(\d+)", grid.strip().lower())
    if not m:
        raise CanonCutError(f"Grid must look like '2x2', got {grid!r}")
    cols, rows = int(m.group(1)), int(m.group(2))
    count = cols * rows
    if names is None:
        names = [f"panel-{i + 1}" for i in range(count)]
    if len(names) != count:
        raise CanonCutError(
            f"Grid {grid} has {count} panels but {len(names)} names were given."
        )
    if not 0 <= inset < 0.25:
        raise CanonCutError("Inset must be between 0 and 0.25.")
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with Image.open(sheet_path) as img:
        img = img.convert("RGB")
        pw, ph = img.width / cols, img.height / rows
        for idx, name in enumerate(names):
            col, row = idx % cols, idx // cols
            box = (
                round(col * pw + pw * inset),
                round(row * ph + ph * inset),
                round((col + 1) * pw - pw * inset),
                round((row + 1) * ph - ph * inset),
            )
            safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or f"panel-{idx+1}"
            out = out_dir / f"{safe}.jpg"
            img.crop(box).save(out, quality=92)
            written.append(out)
    return written


def judge(result: ShotResult, shot: dict[str, Any]) -> None:
    """Fill problems/warnings/verdict from measured values. Pure logic."""
    tol = float(shot.get("duration_tolerance", 0.6))
    if result.expected_duration is not None and result.duration is not None:
        result.duration_delta = round(result.duration - result.expected_duration, 3)
        allowed = max(tol, result.expected_duration * 0.05)
        if abs(result.duration_delta) > allowed:
            result.problems.append(
                f"duration {result.duration:.2f}s vs expected "
                f"{result.expected_duration:.2f}s (off by {result.duration_delta:+.2f}s)"
            )
    if result.expected_ratio and result.width and result.height:
        expected = parse_ratio(result.expected_ratio)
        actual = result.width / result.height
        if abs(actual - expected) / expected > 0.03:
            result.problems.append(
                f"aspect {result.width}x{result.height} does not match "
                f"expected {result.expected_ratio}"
            )
    duration = result.duration or 0.0
    for label, spans, allow_key in (
        ("frozen", result.freeze_spans, "allow_freeze"),
        ("black", result.black_spans, "allow_black"),
    ):
        if not spans or shot.get(allow_key):
            continue
        total = sum(s.duration for s in spans)
        detail = ", ".join(f"{s.start:.1f}-{s.end:.1f}s" for s in spans)
        message = f"{label} span(s) totalling {total:.1f}s: {detail}"
        if duration and total > max(2.0, duration * 0.4):
            result.problems.append(message)
        else:
            result.warnings.append(message)
    if shot.get("require_audio") and not result.has_audio:
        result.problems.append("no audio stream, but the shot requires audio")
    result.verdict = (
        "fail" if result.problems else "warn" if result.warnings else "pass"
    )


def check_shot(
    shot: dict[str, Any], base_dir: Path, out_dir: Path
) -> ShotResult:
    shot_id = str(shot.get("id") or "").strip()
    if not shot_id:
        raise CanonCutError("Every shot needs an 'id'.")
    clip_rel = shot.get("clip")
    if not clip_rel:
        raise CanonCutError(f"Shot {shot_id!r} needs a 'clip' path.")
    clip = (base_dir / str(clip_rel)).resolve()
    if not clip.exists():
        raise CanonCutError(f"Shot {shot_id!r}: clip not found: {clip}")

    result = ShotResult(
        id=shot_id,
        clip=str(clip_rel),
        expected_duration=(
            float(shot["expected_duration"])
            if shot.get("expected_duration") is not None
            else None
        ),
        expected_ratio=shot.get("expected_ratio"),
        notes=str(shot.get("notes", "")),
        checks=[str(c) for c in shot.get("checks", [])],
    )
    info = probe(clip)
    result.duration = info["duration"]
    result.width = info["width"]
    result.height = info["height"]
    result.fps = info["fps"]
    result.has_audio = bool(info["has_audio"])
    result.freeze_spans, result.black_spans = detect_spans(clip, result.duration)

    frames_dir = out_dir / "frames"
    frame_paths: list[tuple[str, Path]] = []
    for label, at in frame_times(result.duration or 0.0):
        out = frames_dir / f"{shot_id}-{label}.jpg"
        extract_frame(clip, at, out)
        frame_paths.append((f"{label} {at:.1f}s", out))
        result.frames.append(str(out.relative_to(out_dir)))

    sheet_items: list[tuple[str, Path]] = []
    if shot.get("reference"):
        ref = (base_dir / str(shot["reference"])).resolve()
        if not ref.exists():
            raise CanonCutError(f"Shot {shot_id!r}: reference not found: {ref}")
        result.reference = str(shot["reference"])
        sheet_items.append(("REFERENCE", ref))
    sheet_items.extend(frame_paths)
    sheet_out = out_dir / f"{shot_id}-contact.jpg"
    make_contact_sheet(sheet_items, sheet_out)
    result.contact_sheet = sheet_out.name

    judge(result, shot)
    return result


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CanonCutError(f"Manifest not found: {path}") from None
    except json.JSONDecodeError as exc:
        raise CanonCutError(f"Manifest is not valid JSON: {exc}") from None
    shots = data.get("shots")
    if not isinstance(shots, list) or not shots:
        raise CanonCutError("Manifest needs a non-empty 'shots' list.")
    ids = [str(s.get("id", "")) for s in shots]
    if len(set(ids)) != len(ids):
        raise CanonCutError(f"Shot ids must be unique, got: {ids}")
    return data


def render_markdown(title: str, results: list[ShotResult]) -> str:
    lines = [f"# {title} — CanonCut review pack", ""]
    counts = {v: sum(1 for r in results if r.verdict == v) for v in ("pass", "warn", "fail")}
    lines.append(
        f"**{counts['pass']} pass · {counts['warn']} warn · {counts['fail']} fail** "
        f"across {len(results)} shot(s). Deterministic signals only — identity, "
        "wardrobe and performance still need eyes on the contact sheets."
    )
    lines.append("")
    for r in results:
        lines.append(f"## {r.id} — {r.verdict.upper()}")
        lines.append("")
        meta = []
        if r.duration is not None:
            meta.append(f"{r.duration:.2f}s")
        if r.width and r.height:
            meta.append(f"{r.width}x{r.height}")
        if r.fps:
            meta.append(f"{r.fps:.0f} fps")
        meta.append("audio" if r.has_audio else "no audio")
        lines.append("- " + " · ".join(meta) + f" · `{r.clip}`")
        for p in r.problems:
            lines.append(f"- ❌ {p}")
        for w in r.warnings:
            lines.append(f"- ⚠️ {w}")
        if r.notes:
            lines.append(f"- Notes: {r.notes}")
        for c in r.checks:
            lines.append(f"- [ ] Check: {c}")
        if r.contact_sheet:
            lines.append("")
            lines.append(f"![{r.id} contact sheet]({r.contact_sheet})")
        lines.append("")
    return "\n".join(lines)


def render_html(title: str, results: list[ShotResult]) -> str:
    counts = {v: sum(1 for r in results if r.verdict == v) for v in ("pass", "warn", "fail")}
    cards = []
    for r in results:
        items = "".join(
            f"<li>{html.escape(p)}</li>" for p in r.problems + r.warnings
        )
        checks = "".join(f"<li>☐ {html.escape(c)}</li>" for c in r.checks)
        img = (
            f'<img src="{html.escape(r.contact_sheet)}" alt="{html.escape(r.id)} contact sheet">'
            if r.contact_sheet
            else ""
        )
        meta = f"{(r.duration or 0):.2f}s · {r.width}x{r.height} · {html.escape(r.clip)}"
        cards.append(
            f'<section class="shot {r.verdict}"><h2>{html.escape(r.id)} '
            f"<span>{r.verdict.upper()}</span></h2><p>{meta}</p>{img}"
            f"<ul>{items}{checks}</ul>"
            + (f"<p>{html.escape(r.notes)}</p>" if r.notes else "")
            + "</section>"
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{html.escape(title)} — CanonCut review pack</title>
<style>
body{{font-family:system-ui,sans-serif;margin:2rem;background:#111;color:#eee}}
.shot{{border:1px solid #333;border-radius:12px;padding:1rem;margin:1rem 0}}
.shot img{{max-width:100%;border-radius:8px}}
.fail span{{color:#ff6b6b}}.warn span{{color:#ffd166}}.pass span{{color:#7bd88a}}
</style></head><body>
<h1>{html.escape(title)} — CanonCut review pack</h1>
<p>{counts['pass']} pass · {counts['warn']} warn · {counts['fail']} fail.
Deterministic signals only — check identity and wardrobe on each contact sheet.</p>
{''.join(cards)}
</body></html>
"""


def build_pack(manifest_path: Path, out_dir: Path) -> list[ShotResult]:
    manifest = load_manifest(manifest_path)
    title = str(manifest.get("title", "Untitled production"))
    out_dir.mkdir(parents=True, exist_ok=True)
    results = [
        check_shot(shot, manifest_path.parent.resolve(), out_dir)
        for shot in manifest["shots"]
    ]
    (out_dir / "report.json").write_text(
        json.dumps(
            {"title": title, "shots": [asdict(r) for r in results]},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (out_dir / "report.md").write_text(
        render_markdown(title, results), encoding="utf-8"
    )
    (out_dir / "report.html").write_text(
        render_html(title, results), encoding="utf-8"
    )
    return results
