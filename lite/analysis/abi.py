"""Resolve members and compare the original game ABI with candidate libraries."""

from lite.analysis.platform import host_platform
from lite.game.network import ICON_METHODS, SCENARIO
from lite.game.targets import HOST, ICONS, is_external, is_game, is_r, pending

VIS_PUBLIC = 1
VIS_PRIVATE = 2
VIS_PROTECTED = 4
STATIC = 8
FINAL = 0x10
INTERFACE = 0x200
ABSTRACT = 0x400
SYNTHETIC = 0x1000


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


def inherited_methods(src, game, original, merged, host_api):
    inherited = []
    for x, m, sig, mode in sorted(src.calls):
        if x not in game or (m, sig) in game[x].methods:
            continue
        before, _ = resolve(original, x, m, sig)
        if not before or before.startswith(HOST) or before in host_api:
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
    return inherited


def interface_callbacks(game, external, original, clean, merged):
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
    return callbacks


def collect(src, lib, api):
    host_api = host_platform(src, api)
    original = host_api | src.classes
    clean = api | lib.classes
    game = {t: c for t, c in src.classes.items() if is_game(t)}
    merged = host_api | lib.classes | game
    external = {
        t: src.classes[t].flags
        for t in src.targets
        if is_external(t) and t not in api and t in src.classes
    }
    injected = set()
    if SCENARIO in game:
        external[ICONS] = VIS_PUBLIC
        injected = {(ICONS, name, sig, 3) for name, sig in ICON_METHODS.items()}
    result = {"types": []}
    for t in sorted(external):
        status = "ok"
        if t not in lib.classes:
            status = "missing"
        elif (external[t] ^ lib.classes[t].flags) & INTERFACE:
            status = "class/interface mismatch"
        elif not lib.classes[t].flags & VIS_PUBLIC:
            status = "review access"
        result["types"].append([status, t])
    for name, refs, field in [
        ("methods", src.calls, False),
        ("injected_methods", injected, False),
        ("fields", src.used_fields, True),
    ]:
        result[name] = []
        for x, m, sig, mode in sorted(refs):
            if x not in external:
                continue
            status, target = member_status(clean, x, m, sig, mode, field)
            result[name].append([status, x, m, sig, mode, target])
    result["inherited"] = inherited_methods(src, game, original, merged, host_api)
    result["callbacks"] = interface_callbacks(game, external, original, clean, merged)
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
        t for t in lib.targets | lib.classes.keys() | lib.type_ids if pending(t)
    )
    result["unexpected_definitions"] = sorted(
        t for t in lib.classes if is_r(t) or t.startswith(HOST)
    )
    result["unresolved_members"] = []
    for field, refs in ((False, lib.calls), (True, lib.used_fields)):
        for x, m, sig, _ in sorted(refs):
            if x in lib.classes and not resolve(clean, x, m, sig, field)[0]:
                result["unresolved_members"].append([x, m, sig])
    return result


ABI_KEYS = (
    "types",
    "methods",
    "injected_methods",
    "fields",
    "inherited",
    "callbacks",
    "resource_fields",
)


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
