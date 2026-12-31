"""Compare APK version markers to the verified dependencies used by the build."""

import re
import zipfile

from lite.inputs import CONFIG


def version_marker(group, name):
    if group.startswith("androidx."):
        return f"META-INF/{group}_{name.removesuffix('-android')}.version"
    if group == "org.jetbrains.kotlinx":
        return "META-INF/" + name.removesuffix("-jvm").replace("-", "_") + ".version"
    if group.startswith(("com.google.", "com.android.billingclient")):
        return name + ".properties"
    return None


def dependency_versions(apk):
    detected, differences = {}, {}
    with zipfile.ZipFile(apk) as z:
        entries = set(z.namelist())
        for line in (CONFIG / "modules.lock").read_text().splitlines():
            group, name, locked, _ = line.split()[0].split(":")
            path = version_marker(group, name)
            if not path or path not in entries or z.getinfo(path).file_size > 4096:
                continue
            value = z.read(path).decode("utf8", "replace").strip()
            if path.endswith(".properties"):
                props = {}
                for row in value.splitlines():
                    key, sep, val = row.partition("=")
                    if sep:
                        props[key.strip()] = val.strip()
                if props.get("client") != name:
                    continue
                value = props.get("version", "")
            # Some AndroidX files contain a Gradle task description instead of a version.
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+(?:-[A-Za-z0-9.-]+)?", value):
                continue
            coordinate = f"{group}:{name}"
            detected[coordinate] = value
            if value != locked:
                differences[coordinate] = {"apk": value, "locked": locked}
    return {"detected": detected, "differences": differences}
