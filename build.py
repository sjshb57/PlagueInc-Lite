"""Build a D8 baseline or an experimental, shrink-only R8 library candidate."""

import argparse
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

from dexscan import GAME, SEPARATE, Index, is_game, is_r
from inputs import CACHE, ROOT, modules, sdk
from platform_api import platform
from verify import resolve


def keep_rules(src, api):
    if GAME + "MainActivity;" not in src.classes:
        raise ValueError("Expected Plague Inc. game classes")
    roots = {
        t
        for t in src.targets
        if t in src.classes and t not in api and not t.startswith((GAME, *SEPARATE))
    }
    for owner, member, sig, _ in src.calls:
        if is_game(owner) or owner in roots:
            declaring, _ = resolve(src.classes, owner, member, sig)
            if declaring and not declaring.startswith((GAME, *SEPARATE)):
                roots.add(declaring)
    # R definitions live in the APK. Do not expose their constant values to R8.
    for t in sorted(roots | {t for t in src.classes if is_r(t)}):
        name = t[1:-1].replace("/", ".")
        if not re.fullmatch(r"[a-zA-Z_$][\w$]*(?:\.[\w$]+)*", name):
            raise ValueError(f"Invalid type name: {t!r}")
        if is_r(t):
            yield f"-dontwarn {name}"
        else:
            yield f"-keep class {name} {{ *; }}"


def unpack(artifacts, tmp, shrink):
    jars, configs = [], []
    for a in artifacts:
        if a.suffix == ".jar":
            jars.append(a)
            continue
        with zipfile.ZipFile(a) as z:
            for i, path in enumerate(sorted(z.namelist())):
                if path == "classes.jar" or (
                    path.startswith("libs/") and path.endswith(".jar")
                ):
                    jar = tmp / f"{a.stem}-{i}.jar"
                    jar.write_bytes(z.read(path))
                    jars.append(jar)
                if shrink and path in {"proguard.txt", "consumer-rules.pro"}:
                    config = tmp / f"{a.stem}-{i}.pro"
                    config.write_bytes(z.read(path))
                    configs.append(config)
    return jars, configs


def build(apk=None):
    artifacts = modules()
    (compiler,) = [a for a in artifacts if a.name.startswith("r8-")]
    artifacts.remove(compiler)
    tool = "R8" if apk else "D8"
    destination = CACHE / ("shrunk.zip" if apk else "candidate.zip")
    with tempfile.TemporaryDirectory(dir=CACHE) as tmpdir:
        tmp = Path(tmpdir)
        jars, configs = unpack(artifacts, tmp, bool(apk))
        output = tmp / "compiled.zip"
        cmd = [
            "java",
            "-Xmx2450m",
            "-cp",
            compiler,
            "com.android.tools.r8." + tool,
            "--min-api",
            "32",
            "--release",
            "--output",
            output,
        ]
        with zipfile.ZipFile(sdk(36 if apk else 32)) as z:
            names = ["android.jar"]
            if apk:
                names.append("optional/org.apache.http.legacy.jar")
            for name in names:
                lib = tmp / Path(name).name
                lib.write_bytes(
                    z.read(next(p for p in z.namelist() if p.endswith("/" + name)))
                )
                cmd.extend(["--lib", lib])
        if apk:
            cmd.append("--no-data-resources")
            headers, _ = unpack(modules(ROOT / "classpath.lock"), tmp, False)
            for header in headers:
                cmd.extend(["--classpath", header])
            src = Index().load(apk, True)
            rules = tmp / "entrypoints.pro"
            rules.write_text(
                "\n".join(keep_rules(src, platform())) + "\n", encoding="utf8"
            )
            for config in [ROOT / "shrink.pro", rules, *configs]:
                cmd.extend(["--pg-conf", config])
        print(f"Compiling {len(jars)} inputs with {tool}", flush=True)
        subprocess.run([*cmd, *jars], check=True)
        result = tmp / destination.name
        with zipfile.ZipFile(output) as z, zipfile.ZipFile(result, "w") as out:
            for file in sorted(z.namelist()):
                if re.fullmatch(r"classes[0-9]*\.dex", file):
                    data = z.read(file)
                    out.writestr(
                        zipfile.ZipInfo(file), data, compress_type=zipfile.ZIP_DEFLATED
                    )
                    print(file, len(data))
        lib = Index().load(result)
        if (
            not lib.classes
            or any(t.startswith(GAME) or is_r(t) for t in lib.classes)
            or any(t.startswith(SEPARATE) for t in lib.classes.keys() | lib.targets)
        ):
            raise ValueError(
                "Empty output or unexpected dependency definitions or references"
            )
        print(f"{len(lib.classes)} classes in {destination}")
        result.replace(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shrink", type=Path, metavar="APK", help="derive R8 roots from a local APK"
    )
    build(parser.parse_args().shrink)
