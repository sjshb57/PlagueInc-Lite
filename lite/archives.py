"""Shared rules for Android archive members and reproducible DEX output."""

import re
import zipfile

DEX = re.compile(r"classes[0-9]*\.dex")


def dex_names(archive, *, only_dex=False):
    """Return consecutive root DEX names in Android load order, regardless of ZIP order."""
    entries = archive.namelist()
    names = [name for name in entries if DEX.fullmatch(name)]
    if only_dex and len(entries) != len(names):
        raise ValueError("Unexpected file in DEX archive")
    if not names:
        raise ValueError("No DEX files")
    expected = ["classes.dex", *(f"classes{i}.dex" for i in range(2, len(names) + 1))]
    if set(names) != set(expected):
        raise ValueError("Expected consecutive, unique root DEX files")
    return expected


def write_dex(out, name, data):
    out.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)


def is_aar_jar(name):
    return name == "classes.jar" or (name.startswith("libs/") and name.endswith(".jar"))
