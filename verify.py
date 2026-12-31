"""Static compatibility check for a candidate set of Android libraries."""

import argparse
import json
import zipfile
from collections import Counter
from pathlib import Path

from dexscan import GAME, SEPARATE, Index, is_game, is_r, pending
from inputs import CACHE, ROOT, sha256
from platform_api import platform

VIS_PUBLIC = 1
VIS_PROTECTED = 4
STATIC = 8
INTERFACE = 0x200
ABSTRACT = 0x400


def walk(classes, root, parents=True):
    todo = [root]
    seen = set()
    while todo:
        t = todo.pop()
        if not t or t in seen or t not in classes:
            continue
        seen.add(t)
        yield t
        c = classes[t]
        if parents:
            todo.extend(reversed(c.interfaces))
            todo.append(c.parent)


def resolve(classes, owner, name, sig, field=False):
    for t in walk(classes, owner, name not in ("<init>", "<clinit>")):
        table = classes[t].fields if field else classes[t].methods
        if (name, sig) in table:
            return t, table[name, sig]
    return "", 0


def member_status(classes, owner, name, sig, mode, is_field=False):
    found, flags = resolve(classes, owner, name, sig, is_field)
    if not found:
        return "missing", ""
    static = mode if is_field else mode == 3
    if bool(flags & STATIC) != static:
        return "static mismatch", found
    if not (
        flags & VIS_PUBLIC
        or (not is_field and mode in (1, 2) and flags & VIS_PROTECTED)
    ):
        return "review access", found
    if (
        not is_field
        and mode in (0, 4)
        and (mode == 4) != bool(classes[owner].flags & INTERFACE)
    ):
        return "invoke kind mismatch", found
    return "ok", found


def abstract_methods(classes, iface):
    return {
        key
        for it in walk(classes, iface)
        if classes[it].flags & INTERFACE
        for key, flags in classes[it].methods.items()
        if flags & ABSTRACT and not flags & STATIC
    }


def collect(src, lib, api):
    # The original input supplies game and R classes. Check each dependency against the candidate and platform only.
    original = api | src.classes
    clean = api | lib.classes
    game = {t: c for t, c in src.classes.items() if is_game(t)}
    merged = clean | game
    external = {
        t
        for t in src.targets
        if not t.startswith((GAME, *SEPARATE)) and t not in api and t in src.classes
    }
    result = {"types": []}
    for t in sorted(external):
        status = "ok"
        if t not in lib.classes:
            status = "missing"
        elif (src.classes[t].flags ^ lib.classes[t].flags) & INTERFACE:
            status = "class/interface mismatch"
        elif not lib.classes[t].flags & VIS_PUBLIC:
            status = "review access"
        result["types"].append([status, t])
    for name, refs, field in [
        ("methods", src.calls, False),
        ("fields", src.used_fields, True),
    ]:
        result[name] = []
        for x, m, sig, mode in sorted(refs):
            if x not in external:
                continue
            status, target = member_status(clean, x, m, sig, mode, field)
            result[name].append([status, x, m, sig, mode, target])
    inherited = []
    for x, m, sig, mode in sorted(src.calls):
        if x not in game or (m, sig) in game[x].methods:
            continue
        before, _ = resolve(original, x, m, sig)
        if not before or before.startswith(GAME) or before in api:
            continue
        after, flags = resolve(merged, x, m, sig)
        status = (
            "ok"
            if after
            and bool(flags & STATIC) == (mode == 3)
            and flags & (VIS_PUBLIC | VIS_PROTECTED)
            else "review"
        )
        inherited.append([status, x, m, sig, before, after])
    result["inherited"] = inherited
    # Direct SDK interfaces and callback implementations in concrete game classes.
    callbacks = []
    for x, c in sorted(game.items()):
        if c.flags & (ABSTRACT | INTERFACE):
            continue
        for iface in c.interfaces:
            if iface not in external:
                continue
            current = abstract_methods(clean, iface)
            previous = abstract_methods(original, iface)
            for m, sig in sorted(current | previous):
                owner, actual = resolve(merged, x, m, sig)
                declared, _ = resolve(clean, iface, m, sig)
                ok = bool(
                    declared
                    and owner
                    and actual & VIS_PUBLIC
                    and not actual & (STATIC | ABSTRACT)
                )
                callbacks.append(["ok" if ok else "review", x, iface, m, sig, owner])
    result["callbacks"] = callbacks
    result["resource_fields"] = []
    for x, m, sig, st in sorted(lib.used_fields):
        if not is_r(x):
            continue
        status, _ = member_status(src.classes, x, m, sig, st, True)
        result["resource_fields"].append([status, x, m, sig])
    result["remaining_sdk_edges"] = sorted(t for t in src.targets if pending(t))
    result["pending_calls"] = sorted(src.pending_calls)
    result["unexpected_game_refs"] = sorted(t for t in src.targets if t not in original)
    result["unresolved_candidate_types"] = sorted(
        t for t in lib.targets if t not in clean and not (is_r(t) and t in src.classes)
    )
    result["sdk_residue"] = sorted(
        t for t in lib.targets | lib.classes.keys() if t.startswith(SEPARATE)
    )
    result["unexpected_definitions"] = sorted(
        t for t in lib.classes if is_r(t) or t.startswith(GAME)
    )
    result["unresolved_members"] = []
    for field, refs in ((False, lib.calls), (True, lib.used_fields)):
        for x, m, sig, _ in sorted(refs):
            if x in lib.classes and not resolve(clean, x, m, sig, field)[0]:
                result["unresolved_members"].append([x, m, sig])
    return result


ABI_KEYS = ("types", "methods", "fields", "inherited", "callbacks", "resource_fields")


def incompatible(report, extra=None):
    if not report["methods"] or any(
        row[0] != "ok" for key in ABI_KEYS for row in report[key]
    ):
        return True
    if (
        report["sdk_residue"]
        or report["unexpected_definitions"]
        or report["unexpected_game_refs"]
    ):
        return True
    return bool(
        extra
        and (
            extra["new_external_types"]
            or extra["styleable_unavailable"]
            or extra["linked"]["mismatches"]
            or extra["entry_points"]["missing"]
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--candidate", type=Path, default=CACHE / "candidate.zip")
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    parser.add_argument(
        "--extended",
        action="store_true",
        help="use API 36 and locked AARs for extra checks",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="also fail on unresolved types, pending SDK or component work and unsupported opcodes",
    )
    args = parser.parse_args()
    src = Index().load(args.apk, True)
    if GAME + "MainActivity;" not in src.classes:
        parser.error("Expected Plague Inc. game classes")
    lib = Index().load(args.candidate)
    api = platform()
    report = collect(src, lib, api)
    summary = {}
    for key in ABI_KEYS:
        summary[key] = dict(Counter(i[0] for i in report[key]))
    for k in [
        "remaining_sdk_edges",
        "pending_calls",
        "unexpected_game_refs",
        "unresolved_candidate_types",
        "sdk_residue",
        "unexpected_definitions",
        "unresolved_members",
    ]:
        summary[k] = len(report[k])
    with zipfile.ZipFile(args.candidate) as z:
        dex_bytes = sum(
            i.file_size
            for i in z.infolist()
            if i.filename.endswith(".dex") and "/" not in i.filename
        )
    summary.update(
        game_classes=sum(is_game(x) for x in src.classes),
        candidate_classes=len(lib.classes),
        source_classes=len(src.classes),
        source_extended_opcodes=sorted(src.modes),
        candidate_extended_opcodes=sorted(lib.modes),
        resource_owners=len({v[1] for v in report["resource_fields"]}),
        candidate_uncompressed_dex_bytes=dex_bytes,
    )
    if args.extended:
        from crosscheck import extended

        extra = extended(args.apk, src, lib, report)
    for key, path in [
        ("source", args.apk),
        ("candidate", args.candidate),
        ("lock", ROOT / "modules.lock"),
        ("classpath", ROOT / "classpath.lock"),
    ]:
        summary[key + "_sha256"] = sha256(path)
    if args.extended:
        summary["extended"] = extra
    args.out.mkdir(exist_ok=True, parents=True)
    for k, data in [("summary", summary), ("details", report)]:
        (args.out / (k + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(json.dumps(summary, indent=2))
    if incompatible(report, summary.get("extended")) or not summary["game_classes"]:
        return 1
    if args.strict and (
        report["unresolved_candidate_types"]
        or report["unresolved_members"]
        or src.modes
        or lib.modes
        or report["remaining_sdk_edges"]
        or report.get("pending_manifest")
        or report.get("absent_aar_components")
    ):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
