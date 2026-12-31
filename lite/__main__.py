"""Build a local Lite APK or inspect individual stages."""

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from . import dependencies, preview, strip
from .analysis.dex import Index
from .analysis.platform import platform
from .inputs import OUT
from .verify import verify


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="python -m lite", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, description in {
        "build": "Build R8 dependencies, strip the game and assemble an unsigned APK",
        "deps": "Build D8 dependencies, or derive R8 keep rules with --shrink APK",
        "verify": "Check a dependency archive and write JSON diagnostics",
        "strip": "Build Lite DEX using an existing dependency archive",
        "preview": "Assemble an unsigned APK from verified Lite DEX",
        "native": "Build only the standalone native Sentry patch without an APK",
    }.items():
        cmd = commands.add_parser(name, help=description, description=description)
        if name == "deps":
            cmd.add_argument("--shrink", type=Path, dest="apk", metavar="APK")
        elif name != "native":
            cmd.add_argument("apk", type=Path)
        if name in ("build", "preview"):
            cmd.add_argument(
                "--lite-mpp",
                action="store_true",
                help="Also package private Lite DEX for Morphe",
            )
        if name in ("verify", "strip"):
            cmd.add_argument("--candidate", type=Path, help="Dependency DEX archive")
        if name == "verify":
            cmd.add_argument(
                "--extended",
                action="store_true",
                help="Check resources, components, AARs and platform references",
            )
            cmd.add_argument(
                "--strict",
                action="store_true",
                help="Return 2 if unresolved items remain",
            )
        default = OUT / "reports" if name == "verify" else OUT
        cmd.add_argument(
            "--out",
            type=Path,
            default=default,
            help=f"Output directory (default: {default})",
        )
    args = parser.parse_args(argv)
    if args.command == "strip" and not args.candidate:
        args.candidate = args.out / "shrunk.zip"
    if args.command == "verify" and not args.candidate:
        args.candidate = OUT / "candidate.zip"
    return args


def run(args, stage):
    if args.command == "native":
        return preview.native(stage)
    if args.command == "verify":
        return verify(
            args.apk, args.candidate, stage, full=args.extended, strict=args.strict
        )
    if args.command == "preview":
        return preview.build(args.apk, args.out, stage, lite_mpp=args.lite_mpp)
    if not args.apk:
        dependencies.build(stage / "candidate.zip")
        return

    src = Index.game(args.apk)
    api = platform()
    if args.command == "strip":
        candidate = args.candidate
        lib = Index().load(candidate)
    else:
        candidate = stage / "shrunk.zip"
        lib = dependencies.build(candidate, src, api)
        if args.command == "deps":
            return

    strip.build(args.apk, candidate, stage, src, lib, api)
    if args.command == "build":
        preview.build(args.apk, stage, stage, lite_mpp=args.lite_mpp)


def execute(args):
    # Keep partial builds away from previous results. Verification reports are
    # useful even when the candidate fails its compatibility checks.
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out) as folder:
        stage = Path(folder)
        status = run(args, stage)
        inputs = {
            p.resolve()
            for p in (getattr(args, "apk", None), getattr(args, "candidate", None))
            if p
        }
        files = sorted(stage.iterdir())
        for path in files:
            target = args.out / path.name
            if target.resolve() in inputs or target.is_dir():
                raise ValueError(f"Conflicting output: {target}")
        for path in files:
            target = path.replace(args.out / path.name)
            if args.command != "verify":
                print(target)
        return status or 0


def main(argv=None):
    args = parse_args(argv)
    try:
        return execute(args)
    except (
        OSError,
        ValueError,
        zipfile.BadZipFile,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"lite {args.command}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
