"""Assemble and check the local unsigned APK."""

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

from lite import __version__
from lite.analysis.dex import Index
from lite.analysis.resources import xml_elements, xml_entries
from lite.archives import DEX, dex_names
from lite.game.targets import pending
from lite.inputs import ROOT, modules, pinned, sha256

TARGET = ("com.miniclip.plagueinc", "1.28.3", 185279581)
MANIFEST = "AndroidManifest.xml"
GAME_LIB = "lib/arm64-v8a/libPlagueIncAndroidNative.so"
SIGNATURE = re.compile(
    r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC)|SIG-[^/]+)", re.IGNORECASE
)


def check_target(apk, *, require_native=True):
    with zipfile.ZipFile(apk) as src:
        names = src.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate APK entries")
        required = [MANIFEST, "resources.arsc"]
        if require_native:
            required.extend((GAME_LIB, "lib/arm64-v8a/libc++_shared.so"))
        for name in required:
            if name not in names:
                raise ValueError(f"Missing {name} in source APK")
        if require_native and any(
            n != GAME_LIB
            and n.startswith("lib/")
            and n.endswith("/libPlagueIncAndroidNative.so")
            for n in names
        ):
            raise ValueError("Expected a single arm64 game library")
        try:
            tag, attrs = next(xml_elements(src.read(MANIFEST)))
        except (StopIteration, IndexError, struct.error) as exc:
            raise ValueError("Invalid AndroidManifest.xml") from exc
        actual = (
            attrs.get("package"),
            attrs.get("versionName"),
            attrs.get("versionCode"),
        )
        if tag != "manifest" or actual != TARGET or attrs.get("versionCodeMajor", 0):
            raise ValueError(
                f"Expected {TARGET[0]} {TARGET[1]} ({TARGET[2]}), got {actual}"
            )


def check_input(apk, dex, report):
    if (
        not isinstance(report, dict)
        or report.get("lite_version") != __version__
        or sha256(apk) != report.get("source_sha256")
        or sha256(dex) != report.get("output_sha256")
    ):
        raise ValueError(
            "APK, DEX or Lite version changed. Rerun python -m lite strip on this APK"
        )
    index = Index().load(dex)
    if any(pending(t) for t in index.type_ids):
        raise ValueError("SDK types still present")
    return index.classes.keys()


def prepare(apk, src, tmp, classes, cp):
    subprocess.run(["java", "-cp", cp, "PreviewKt", apk, tmp], check=True)
    manifest = (tmp / MANIFEST).read_bytes()
    native = (tmp / Path(GAME_LIB).name).read_bytes()
    roots = xml_entries(manifest, True)
    missing = roots - classes
    if missing or not roots:
        raise ValueError(f"Unresolved manifest entries: {sorted(missing)}")
    if b"libsentry.so\0" in native or b"\0sentry_" in native:
        raise ValueError("Native Sentry still present")
    print(
        f"Manifest: {len(roots)} resolved entries, {len(xml_entries(src.read(MANIFEST), True) - roots)} removed"
    )
    removed = set((tmp / "removed.txt").read_bytes().decode().split("\0")) - {""}
    native_count = sum(name.startswith("lib/") for name in removed)
    assets = sum(name.startswith("assets/") for name in removed)
    roots_removed = sum("/" not in name for name in removed)
    metadata = sum(name.startswith("META-INF/") for name in removed)
    directory_files = len(removed) - native_count - assets - roots_removed - metadata
    print(
        f"Removed {native_count} SDK libraries, {assets} ad asset entries "
        f"and {roots_removed} root files, plus {metadata} SDK metadata files "
        f"and {directory_files} other SDK directory entries"
    )
    return {MANIFEST: manifest, GAME_LIB: native}, removed


def preserve(name, removed):
    return not (DEX.fullmatch(name) or SIGNATURE.fullmatch(name) or name in removed)


def copy_entry(out, info, stream):
    dest = zipfile.ZipInfo(info.filename, info.date_time)
    dest.compress_type = (
        zipfile.ZIP_STORED if info.filename == "resources.arsc" else info.compress_type
    )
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
    names = dex_names(dex, only_dex=True)
    if any(
        n == "resources.arsc" or n.startswith("res/")
        for n in set(removed) | changes.keys()
    ):
        raise ValueError("Refusing to change packaged resources")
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
        for name in names:
            with dex.open(name) as stream:
                copy_entry(out, dex.getinfo(name), stream)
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


def compile_tools(tmp, *extra):
    jars = [
        *modules("preview.lock"),
        pinned("modules.lock", "kotlinx-coroutines-core-jvm"),
        pinned("classpath.lock", "annotations"),
    ]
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
            *sorted((ROOT / "apk").glob("*.kt")),
            *extra,
        ],
        check=True,
    )
    return os.pathsep.join([str(output), cp])


def build(apk, source_dir, out):
    dex = source_dir / "lite.zip"
    report = json.loads((source_dir / "lite.json").read_text(encoding="utf8"))
    classes = check_input(apk, dex, report)
    target = out / "lite-unsigned.apk"
    with tempfile.TemporaryDirectory(dir=out) as folder:
        tmp = Path(folder)
        cp = compile_tools(tmp)
        with zipfile.ZipFile(apk) as src, zipfile.ZipFile(dex) as payload:
            changes, removed = prepare(apk, src, tmp, classes, cp)
            assemble(src, payload, changes, target, removed)
            if not any(
                n.startswith("res/") and not n.endswith("/") for n in src.namelist()
            ):
                print(
                    "Missing res/ in source. Use a complete matching APK for installation."
                )
            if not any(
                n.startswith("assets/") and not n.endswith("/") and n not in removed
                for n in src.namelist()
            ):
                print(
                    "No assets left in APK. Restore the matching game assets before signing and testing."
                )
        print(f"{target.name}  {sha256(target)}")
