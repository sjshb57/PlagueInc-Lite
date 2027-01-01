"""Extra diagnostics: API 36, Apache legacy and unlinked styleable indices."""

import collections
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO

from lite.analysis.resources import audit, entry_points
from lite.archives import is_aar_jar
from lite.game.targets import is_game
from lite.inputs import COMPILE_API, MIN_API, modules, sdk_file


def class_names(jar):
    with zipfile.ZipFile(jar) as z:
        return {"L" + n[:-6] + ";" for n in z.namelist() if n.endswith(".class")}


def check_entries(apk, lib, inputs, declarations, report):
    manifest, views, services = entry_points(apk)
    manifest = {t for t in manifest if not is_game(t)}
    report["pending_manifest"] = sorted(manifest - lib.classes.keys())
    report["absent_aar_components"] = sorted(
        (declarations & lib.classes.keys()) - manifest
    )
    report["unbundled_views"] = sorted(t for t in views - inputs if not is_game(t))
    expected = views & inputs
    missing = []
    for t in sorted(expected):
        method = ("<init>", "(Landroid/content/Context;Landroid/util/AttributeSet;)V")
        if t not in lib.classes or not lib.classes[t].methods.get(method, 0) & 1:
            missing.append(t)
    report["missing_view_constructors"] = missing
    report["missing_providers"] = sorted(
        t
        for t in services
        if t not in lib.classes
        or not lib.classes[t].methods.get(("<init>", "()V"), 0) & 1
    )
    report["missing_manifest_classes"] = sorted(
        (manifest & inputs) - lib.classes.keys()
    )
    return {
        "manifest_pending": len(report["pending_manifest"]),
        "absent_aar_components": len(report["absent_aar_components"]),
        "views": len(expected),
        "unbundled_views": len(report["unbundled_views"]),
        "providers": len(services),
        "missing": len(missing)
        + len(report["missing_providers"])
        + len(report["missing_manifest_classes"]),
    }


def group_platform_types(src, report):
    newer = class_names(BytesIO(sdk_file(COMPILE_API)))
    apache = class_names(
        BytesIO(sdk_file(MIN_API, "optional/org.apache.http.legacy.jar"))
    )
    groups = collections.defaultdict(list)
    for name in report["unresolved_candidate_types"]:
        cat = (
            f"API{COMPILE_API}"
            if name in newer
            else "legacy"
            if name in apache
            else "other"
        )
        groups[cat].append(name)
    report["platform_groups"] = dict(groups)
    report["new_external_types"] = [
        name
        for name in report["unresolved_candidate_types"]
        if name not in src.type_ids
    ]
    return {k: len(v) for k, v in groups.items()}


def library_metadata():
    raw = {}
    inputs, declarations = set(), set()
    for path in modules():
        if path.suffix != ".aar":
            if not path.name.startswith("r8-"):
                inputs.update(class_names(path))
            continue
        with zipfile.ZipFile(path) as aar:
            for name in aar.namelist():
                if is_aar_jar(name):
                    inputs.update(class_names(BytesIO(aar.read(name))))
            xml = ET.fromstring(aar.read("AndroidManifest.xml"))
            pkg = xml.get("package", "")
            for element in xml.findall("./application/*"):
                if element.tag in {"activity", "receiver", "provider", "service"}:
                    name = element.get(
                        "{http://schemas.android.com/apk/res/android}name", ""
                    )
                    if name:
                        if name.startswith("."):
                            name = pkg + name
                        declarations.add("L" + name.replace(".", "/") + ";")
            if "R.txt" not in aar.namelist():
                continue
            for row in aar.read("R.txt").decode().splitlines():
                if row.startswith("int styleable "):
                    _, _, n, value = row.split()
                    raw["L" + pkg.replace(".", "/") + "/R$styleable;", n] = int(
                        value, 0
                    )
    return raw, inputs, declarations


def extended(apk, src, lib, report):
    groups = group_platform_types(src, report)
    raw, inputs, declarations = library_metadata()
    diffs = []
    matched = 0
    missing = []
    for _, name, f, sig in report["resource_fields"]:
        if sig != "I" or not name.endswith("/R$styleable;"):
            continue
        a = raw.get((name, f))
        b = src.static_ints.get((name, f))
        if a is None or b is None:
            missing.append([name, f, a, b])
        elif a != b:
            diffs.append([name, f, a, b])
        else:
            matched += 1
    report["styleable_different_order"] = diffs
    report["styleable_unavailable"] = missing
    return {
        "linked": audit(apk, src, report),
        "entry_points": check_entries(apk, lib, inputs, declarations, report),
        "by_platform": groups,
        "new_external_types": len(report["new_external_types"]),
        "styleable_same": matched,
        "styleable_reordered": len(diffs),
        "styleable_unavailable": len(missing),
    }
