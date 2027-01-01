"""Fetch pinned build inputs, including SDK archives, into a local cache."""

import hashlib
import subprocess
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
CACHE = ROOT / "cache"
OUT = ROOT / "out"
MIN_API = 32
COMPILE_API = 36
PLATFORMS = {
    32: (
        "platform-32_r01.zip",
        "01d8da1c900e70fcf5da39767d5444e39928935b1a5927055ce749fc348ca7ae",
    ),
    36: (
        "platform-36_r02.zip",
        "37607369a28c5b640b3a7998868d45898ebcb777565a0e85f9acf36f29631d2e",
    ),
}


def sha256(path):
    with path.open("rb") as f:
        digest = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url, digest):
    CACHE.mkdir(exist_ok=True)
    target = CACHE / url.rsplit("/", 1)[1]
    if target.is_file():
        if sha256(target) != digest:
            raise ValueError(f"Checksum mismatch. Remove corrupt cache entry: {target}")
        return target
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        part = Path(tmp) / target.name
        subprocess.run(
            [
                "curl",
                "--max-time",
                "180",
                "--retry",
                "2",
                "-fsSL",
                url,
                "-o",
                str(part),
            ],
            check=True,
        )
        if sha256(part) != digest:
            raise ValueError(f"Checksum mismatch: {url}")
        part.replace(target)
    return target


def sdk_file(api, name="android.jar"):
    archive, digest = PLATFORMS[api]
    path = fetch("https://dl.google.com/android/repository/" + archive, digest)
    with zipfile.ZipFile(path) as z:
        (entry,) = (p for p in z.namelist() if p.endswith("/" + name))
        return z.read(entry)


def locked_modules(lock="modules.lock"):
    for line in (CONFIG / lock).read_text().splitlines():
        coord, digest = line.split()
        group, name, version, kind = coord.split(":")
        yield group, name, version, kind, digest


def artifact(module):
    group, name, version, kind, digest = module
    base = (
        "https://repo.maven.apache.org/maven2/"
        if group.startswith(
            (
                "com.squareup.",
                "org.",
                "com.google.guava",
                "io.github.",
                "com.beust",
                "com.google.code.findbugs",
            )
        )
        else "https://dl.google.com/dl/android/maven2/"
    )
    url = base + group.replace(".", "/") + f"/{name}/{version}/{name}-{version}.{kind}"
    return fetch(url, digest)


def pinned(lock, name):
    (module,) = (entry for entry in locked_modules(lock) if entry[1] == name)
    return artifact(module)


def modules(lock="modules.lock"):
    with ThreadPoolExecutor(5) as pool:
        return list(pool.map(artifact, locked_modules(lock)))
