"""Build a local unsigned APK and optional Morphe bundle from verified Lite DEX."""

import argparse
import io
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

from dexscan import Index, pending
from inputs import CACHE, ROOT, artifact, modules, sdk, sha256
from resources import xml_entries

MANIFEST = "AndroidManifest.xml"
GAME = "lib/arm64-v8a/libPlagueIncAndroidNative.so"
DEX = re.compile(r"classes[0-9]*\.dex")
SIGNATURE = re.compile(
    r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC)|SIG-[^/]+)", re.I
)


def pinned(lock, name):
    (line,) = (
        line
        for line in (ROOT / lock).read_text().splitlines()
        if line.split(":")[1] == name
    )
    return artifact(line)


def compile_preview(tmp):
    jars = modules(ROOT / "preview.lock")
    jars.extend(
        [
            pinned("tools.lock", "smali-dexlib2"),
            pinned("modules.lock", "kotlinx-coroutines-core-jvm"),
            pinned("classpath.lock", "annotations"),
        ]
    )
    cp = os.pathsep.join(map(str, jars))
    output = tmp / "preview.jar"
    subprocess.run(
        [
            "java",
            "-cp",
            cp,
            "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
            "-no-stdlib",
            "-no-reflect",
            "-classpath",
            cp,
            "-d",
            output,
            ROOT / "Preview.kt",
            *sorted((ROOT / "morphe").rglob("*.kt")),
        ],
        check=True,
    )
    return output, cp


def write_payload(out, payload):
    root = "extensions/plagueinc/"
    with zipfile.ZipFile(payload) as dex:
        names = dex.namelist()
        expected = ["classes.dex"] + [
            f"classes{i}.dex" for i in range(2, len(names) + 1)
        ]
        if sorted(names) != sorted(expected):
            raise ValueError("Expected consecutive root DEX files")
        out.writestr(zipfile.ZipInfo(root + "dex.list"), "\n".join(expected))
        for name in expected:
            out.writestr(
                zipfile.ZipInfo(root + name), dex.read(name), zipfile.ZIP_DEFLATED
            )


def build_patch(tmp, compiled, cp, payload=None):
    stem = "PlagueInc-Lite" if payload else "PlagueInc-Native-Sentry"
    exclude = "RemoveNativeSentryPatchKt" if payload else "LitePatchKt"
    patch = tmp / "native.jar"
    version = pinned("preview.lock", "morphe-patcher").stem.removeprefix(
        "morphe-patcher-"
    )
    with zipfile.ZipFile(compiled) as src, zipfile.ZipFile(patch, "w") as out:
        out.writestr(
            zipfile.ZipInfo("META-INF/MANIFEST.MF"),
            f"Manifest-Version: 1.0\r\nName: {stem}\r\nVersion: 0.2.0\r\n"
            f"Patcher-Version: {version}\r\n\r\n",
        )
        for entry in src.infolist():
            if (
                entry.filename.startswith("app/")
                and entry.filename.endswith(".class")
                and exclude not in entry.filename
            ):
                out.writestr(entry, src.read(entry))
    android = tmp / "android.jar"
    with zipfile.ZipFile(sdk()) as z:
        android.write_bytes(
            z.read(next(n for n in z.namelist() if n.endswith("/android.jar")))
        )
    cmd = [
        "java",
        "-cp",
        pinned("modules.lock", "r8"),
        "com.android.tools.r8.D8",
        "--min-api",
        "26",
        "--release",
        "--lib",
        android,
        "--output",
        tmp,
    ]
    for jar in cp.split(os.pathsep):
        cmd.extend(["--classpath", jar])
    subprocess.run([*cmd, patch], check=True)
    with zipfile.ZipFile(patch, "a") as out:
        out.writestr(zipfile.ZipInfo("classes.dex"), (tmp / "classes.dex").read_bytes())
        if payload:
            write_payload(out, payload)
    target = CACHE / (stem + ".mpp")
    patch.replace(target)
    print(target)


def check_input(apk, dex, report):
    if sha256(apk) != report["source_sha256"] or sha256(dex) != report["output_sha256"]:
        raise ValueError("APK or DEX changed. Rerun strip_game.py on this APK")
    index = Index().load(dex)
    if any(pending(t) for t in index.type_ids):
        raise ValueError("SDK types still present")
    return index.classes.keys()


def prepare(apk, src, tmp, classes, compiled, cp):
    names = src.namelist()
    if len(names) != len(set(names)):
        raise ValueError("Duplicate APK entries")
    cp = str(compiled) + os.pathsep + cp
    subprocess.run(["java", "-cp", cp, "PreviewKt", apk, tmp], check=True)
    manifest = (tmp / MANIFEST).read_bytes()
    native = (tmp / Path(GAME).name).read_bytes()
    roots = xml_entries(manifest, True)
    missing = roots - classes
    if missing or not roots:
        raise ValueError(f"Unresolved manifest entries: {sorted(missing)}")
    if b"libsentry.so\0" in native or b"\0sentry_" in native:
        raise ValueError("Native Sentry still present")
    print(
        f"Manifest: {len(roots)} resolved entries, {len(xml_entries(src.read(MANIFEST), True) - roots)} removed"
    )
    removed = set((tmp / "removed.txt").read_text().splitlines())
    print(f"Removed {len(removed)} native SDK libraries")
    return {MANIFEST: manifest, GAME: native}, removed


def preserve(name, removed):
    return not (DEX.fullmatch(name) or SIGNATURE.fullmatch(name) or name in removed)


def copy_entry(out, info, stream):
    # Recalculate local-header padding. Never carry old signing blocks or offsets.
    dest = zipfile.ZipInfo(info.filename, info.date_time)
    dest.compress_type = info.compress_type
    dest.external_attr = info.external_attr
    if dest.compress_type == zipfile.ZIP_STORED:
        align = 16384 if dest.filename.endswith(".so") else 4
        offset = out.fp.tell() + 30 + len(dest.filename.encode("utf8"))
        if offset % align:
            padding = -(offset + 6) % align
            dest.extra = struct.pack("<HHH", 0xD935, padding + 2, align) + bytes(
                padding
            )
    with out.open(dest, "w") as target:
        shutil.copyfileobj(stream, target, 1024 * 1024)


def assemble(src, dex, changes, output, removed=()):
    with zipfile.ZipFile(output, "w") as out:
        for entry in src.infolist():
            name = entry.filename
            if preserve(name, removed):
                with (
                    io.BytesIO(changes[name])
                    if name in changes
                    else src.open(entry) as stream
                ):
                    copy_entry(out, entry, stream)
        for entry in dex.infolist():
            if not DEX.fullmatch(entry.filename):
                raise ValueError("Unexpected file in DEX archive")
            with dex.open(entry) as stream:
                copy_entry(out, entry, stream)

    with zipfile.ZipFile(output) as result:
        expected = {n for n in src.namelist() if preserve(n, removed)} | set(
            dex.namelist()
        )
        if set(result.namelist()) != expected or result.testzip():
            raise ValueError("Invalid APK entry list or CRC")
        for name in expected:
            source = dex if DEX.fullmatch(name) else src
            if name in changes:
                if result.read(name) != changes[name]:
                    raise ValueError(f"Incorrect replacement: {name}")
            elif result.getinfo(name).CRC != source.getinfo(name).CRC:
                raise ValueError(f"Unexpected content change: {name}")


def main(apk, lite_mpp=False):
    CACHE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        tmp = Path(folder)
        if apk is None:
            build_patch(tmp, *compile_preview(tmp))
            return
        dex = CACHE / "lite.zip"
        target = CACHE / "lite-unsigned.apk"
        if target.resolve() == apk.resolve():
            raise ValueError("Output must differ from input")
        report = json.loads((CACHE / "lite.json").read_text(encoding="utf8"))
        classes = check_input(apk, dex, report)
        compiled, cp = compile_preview(tmp)
        with zipfile.ZipFile(apk) as src, zipfile.ZipFile(dex) as payload:
            changes, removed = prepare(apk, src, tmp, classes, compiled, cp)
            assemble(src, payload, changes, tmp / target.name, removed)
            if not any(
                n.startswith("assets/") and not n.endswith("/") for n in src.namelist()
            ):
                print(
                    "No assets in source. Restore the matching assets before signing and testing."
                )
        if lite_mpp:
            build_patch(tmp, compiled, cp, dex)
        (tmp / target.name).replace(target)
        print(f"{target}  {sha256(target)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("apk", type=Path, nargs="?")
    group.add_argument(
        "--mpp",
        action="store_true",
        help="Build the standalone native patch without an APK",
    )
    parser.add_argument(
        "--lite-mpp",
        action="store_true",
        help="Also package the verified game DEX for private use in Morphe",
    )
    args = parser.parse_args()
    if args.lite_mpp and args.apk is None:
        parser.error("--lite-mpp requires a source APK")
    main(args.apk, args.lite_mpp)
