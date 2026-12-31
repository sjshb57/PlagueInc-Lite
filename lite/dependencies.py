"""Build a D8 baseline or an experimental, shrink-only R8 library candidate."""

import re
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

from lite.analysis.abi import resolve
from lite.analysis.dex import Index
from lite.archives import dex_names, is_aar_jar, write_dex
from lite.game.targets import GAME, SEPARATE, is_game, is_r
from lite.inputs import COMPILE_API, CONFIG, MIN_API, modules, sdk_file


def keep_rules(src, api):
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


def write_jar(jar, data, shrink):
    # Billing references CCTDestination. Only the backend discovered via the removed
    # manifest service can be dropped before R8 follows its dependencies.
    if not shrink or not jar.name.startswith("transport-backend-cct-"):
        jar.write_bytes(data)
        return
    factory = "com/google/android/datatransport/cct/CctBackendFactory.class"
    with zipfile.ZipFile(BytesIO(data)) as src, zipfile.ZipFile(jar, "w") as out:
        for entry in src.infolist():
            if entry.filename != factory:
                out.writestr(entry, src.read(entry))


def unpack(artifacts, tmp, shrink):
    jars, configs = [], []
    for a in artifacts:
        if a.suffix == ".jar":
            jars.append(a)
            continue
        with zipfile.ZipFile(a) as z:
            for i, path in enumerate(sorted(z.namelist())):
                if is_aar_jar(path):
                    jar = tmp / f"{a.stem}-{i}.jar"
                    write_jar(jar, z.read(path), shrink)
                    jars.append(jar)
                if shrink and path in {"proguard.txt", "consumer-rules.pro"}:
                    config = tmp / f"{a.stem}-{i}.pro"
                    config.write_bytes(z.read(path))
                    configs.append(config)
    return jars, configs


def build(destination, src=None, api=None):
    artifacts = modules()
    (compiler,) = [a for a in artifacts if a.name.startswith("r8-")]
    artifacts.remove(compiler)
    shrink = src is not None
    tool = "R8" if shrink else "D8"
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmpdir:
        tmp = Path(tmpdir)
        jars, configs = unpack(artifacts, tmp, shrink)
        output = tmp / "compiled.zip"
        cmd = [
            "java",
            "-Xmx2450m",
            "-cp",
            compiler,
            "com.android.tools.r8." + tool,
            "--min-api",
            str(MIN_API),
            "--release",
            "--output",
            output,
        ]
        names = ["android.jar"]
        if shrink:
            names.append("optional/org.apache.http.legacy.jar")
        for name in names:
            lib = tmp / Path(name).name
            lib.write_bytes(sdk_file(COMPILE_API if shrink else MIN_API, name))
            cmd.extend(["--lib", lib])
        if shrink:
            cmd.append("--no-data-resources")
            headers, _ = unpack(modules("classpath.lock"), tmp, False)
            for header in headers:
                cmd.extend(["--classpath", header])
            rules = tmp / "entrypoints.pro"
            rules.write_text("\n".join(keep_rules(src, api)) + "\n", encoding="utf8")
            for config in [CONFIG / "shrink.pro", rules, *configs]:
                cmd.extend(["--pg-conf", config])
        print(f"Compiling {len(jars)} inputs with {tool}", flush=True)
        subprocess.run([*cmd, *jars], check=True)
        with zipfile.ZipFile(output) as z, zipfile.ZipFile(destination, "w") as out:
            for name in dex_names(z):
                data = z.read(name)
                write_dex(out, name, data)
                print(name, len(data))
        lib = Index().load(destination)
        if (
            not lib.classes
            or any(t.startswith(GAME) or is_r(t) for t in lib.classes)
            or any(t.startswith(SEPARATE) for t in lib.type_ids)
        ):
            raise ValueError(
                "Empty output or unexpected dependency definitions or references"
            )
        print(f"{len(lib.classes)} classes in {destination.name}")
        return lib
