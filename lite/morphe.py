"""Compile only the chosen Morphe entry point and package its Android DEX."""

import os
import subprocess
import zipfile

from lite.archives import dex_names, write_dex
from lite.inputs import MIN_API, ROOT, modules, pinned, sdk_file

MORPHE = ROOT / "morphe"
PATCHES = MORPHE / "patches/src/main/kotlin/app/sjshb57/patches/plagueinc/cleanup"
LITE = "LitePatch.kt"
NATIVE = "RemoveNativeSentryPatch.kt"


def sources(entry):
    common = [
        PATCHES / name for name in ("LiteRules.kt", "NativePatch.kt", "NativeSentry.kt")
    ]
    if entry != NATIVE:
        common.append(MORPHE / "preview/Preview.kt")
    if entry:
        common.append(PATCHES / entry)
    return common


def compile_tools(tmp, entry=None, *, extra=()):
    jars = modules("preview.lock")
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
            *sources(entry),
            *extra,
        ],
        check=True,
    )
    return output, jars


def write_payload(out, payload):
    root = "extensions/plagueinc/"
    with zipfile.ZipFile(payload) as dex:
        names = dex_names(dex, only_dex=True)
        out.writestr(zipfile.ZipInfo(root + "dex.list"), "\n".join(names))
        for name in names:
            write_dex(out, root + name, dex.read(name))


def build_patch(tmp, out_dir, compiled, jars, payload=None):
    stem = "PlagueInc-Lite" if payload else "PlagueInc-Native-Sentry"
    patch = tmp / "patch.jar"
    (patcher,) = (jar for jar in jars if jar.name.startswith("morphe-patcher-"))
    version = patcher.stem.removeprefix("morphe-patcher-")
    with zipfile.ZipFile(compiled) as src, zipfile.ZipFile(patch, "w") as out:
        out.writestr(
            zipfile.ZipInfo("META-INF/MANIFEST.MF"),
            f"Manifest-Version: 1.0\r\nName: {stem}\r\nVersion: 0.5.0\r\n"
            f"Patcher-Version: {version}\r\n\r\n",
        )
        for entry in src.infolist():
            if entry.filename.startswith("app/") and entry.filename.endswith(".class"):
                out.writestr(
                    zipfile.ZipInfo(entry.filename),
                    src.read(entry),
                    zipfile.ZIP_DEFLATED,
                )
    android = tmp / "android.jar"
    android.write_bytes(sdk_file(MIN_API))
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
    for jar in jars:
        cmd.extend(["--classpath", jar])
    subprocess.run([*cmd, patch], check=True)
    with zipfile.ZipFile(patch, "a") as out:
        out.writestr(zipfile.ZipInfo("classes.dex"), (tmp / "classes.dex").read_bytes())
        if payload:
            out.writestr(
                zipfile.ZipInfo("extensions/plagueinc/version"),
                (tmp / "version").read_bytes(),
            )
            write_payload(out, payload)
    patch.replace(out_dir / (stem + ".mpp"))
