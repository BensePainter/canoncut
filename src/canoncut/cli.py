"""Command-line interface for CanonCut."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .core import CanonCutError, build_pack, check_shot, split_sheet


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="canoncut",
        description=(
            "Keep the canon in every cut: split character reference sheets, "
            "then build per-shot evidence packs for AI-generated video."
        ),
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_split = sub.add_parser(
        "split-sheet", help="Split a character reference sheet into panels"
    )
    p_split.add_argument("sheet", type=Path)
    p_split.add_argument("--grid", default="2x2", help="Panels as COLSxROWS (default 2x2)")
    p_split.add_argument(
        "--names",
        help="Comma-separated panel names, left-to-right, top-to-bottom",
    )
    p_split.add_argument("--out", type=Path, default=Path("refs"))
    p_split.add_argument(
        "--inset",
        type=float,
        default=0.02,
        help="Fraction of each panel to trim from every edge (default 0.02)",
    )

    p_pack = sub.add_parser(
        "pack", help="Build a review pack from a shot manifest (JSON)"
    )
    p_pack.add_argument("manifest", type=Path)
    p_pack.add_argument("--out", type=Path, default=Path("review"))
    p_pack.add_argument(
        "--no-fail-exit",
        action="store_true",
        help="Exit 0 even when shots fail (default: exit 2 on any fail)",
    )

    p_check = sub.add_parser("check", help="Check a single clip")
    p_check.add_argument("clip", type=Path)
    p_check.add_argument("--expected-duration", type=float)
    p_check.add_argument("--ratio", help="Expected aspect ratio, e.g. 9:16")
    p_check.add_argument("--reference", type=Path)
    p_check.add_argument("--out", type=Path, default=Path("review"))
    p_check.add_argument("--json", action="store_true", help="Print JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "split-sheet":
            names = (
                [n.strip() for n in args.names.split(",") if n.strip()]
                if args.names
                else None
            )
            written = split_sheet(args.sheet, args.grid, names, args.out, args.inset)
            for path in written:
                print(path)
            return 0

        if args.command == "pack":
            results = build_pack(args.manifest, args.out)
            for r in results:
                print(f"{r.id}: {r.verdict.upper()}")
                for p in r.problems:
                    print(f"  FAIL {p}")
                for w in r.warnings:
                    print(f"  WARN {w}")
            print(f"Review pack: {args.out / 'report.html'}")
            failed = any(r.verdict == "fail" for r in results)
            return 0 if (args.no_fail_exit or not failed) else 2

        if args.command == "check":
            clip = args.clip.resolve()
            shot = {
                "id": clip.stem,
                "clip": clip.name,
                "expected_duration": args.expected_duration,
                "expected_ratio": args.ratio,
            }
            if args.reference:
                shot["reference"] = str(args.reference.resolve())
            args.out.mkdir(parents=True, exist_ok=True)
            result = check_shot(shot, clip.parent, args.out)
            if args.json:
                print(json.dumps(asdict(result), indent=2, ensure_ascii=False))
            else:
                print(f"{result.id}: {result.verdict.upper()}")
                for p in result.problems:
                    print(f"  FAIL {p}")
                for w in result.warnings:
                    print(f"  WARN {w}")
                print(f"Contact sheet: {args.out / (result.contact_sheet or '')}")
            return 2 if result.verdict == "fail" else 0
    except CanonCutError as exc:
        print(f"canoncut: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
