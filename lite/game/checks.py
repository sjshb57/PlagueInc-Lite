"""Post-assembly checks for JNI, activity launches, resources and game calls."""

from collections import Counter
from dataclasses import replace

from lite.analysis.abi import STATIC, resolve
from lite.analysis.platform import host_platform

from .main_bar import EDITS
from .targets import GAME, HELPERS, HOST, MAIN, TELEMETRY, is_r, pending


def native_methods(index):
    return {
        (t, m, s, f)
        for t, c in index.classes.items()
        if t.startswith(HOST)
        for (m, s), f in c.methods.items()
        if f & 0x100
    }


def verify_calls(before, after):
    protected = tuple(
        GAME + t
        for t in ("jni/", "AgeGate", "PurchaseManager", "Snapshots", "SocialService")
    )
    # These queries only decide which ad action or label is displayed.
    ad_ui = {
        ("setHudVisibility", "World", "isCureModeActive"),
        ("showRewardAd", "Genes", "getGeneState"),
    }
    redirects = Counter()
    for site, count in (before - after).items():
        owner, method, _, t, m, sig, _ = site
        if m.startswith("safedk_") and "_startActivity" in m:
            (target,) = (
                s[3:]
                for s in before
                if s[:3] == (t, m, sig) and s[4].startswith("startActivity")
            )
            redirects[site[:3] + target] += count
            continue
        if not t.startswith(protected) or (t + "->" + m + sig).startswith(TELEMETRY):
            continue
        if (method, t.split("/")[-1][:-1], m) in ad_ui:
            continue
        if (
            owner == GAME + "menu/LoadoutMenu$ThreeButton;"
            and t == GAME + "jni/GameSetup;"
            and m == "getOutbreakAdPopupButton1"
        ):
            continue
        raise ValueError(f"Lost game call: {site}")
    if redirects - (after - before):
        raise ValueError("An activity launch was not restored at its original caller")


def check_edits(host):
    for owner, signature in EDITS:
        cls = host.classes.get(GAME + owner + ";")
        name, descriptor = signature.split("(", 1)
        if not cls or (name, "(" + descriptor) not in cls.methods:
            raise ValueError(f"Missing edit target: {owner}->{signature}")


def check_host(src, host, lib, api, kept, unused):
    if kept != host.classes.keys() or not host.classes.keys().isdisjoint(lib.classes):
        raise ValueError("Missing or duplicate classes after assembly")
    check_edits(host)
    native = native_methods(src)
    if not native or native != native_methods(host):
        raise ValueError("JNI declarations changed")
    for t in kept:
        if not is_r(t):
            continue
        expected = src.classes[t]
        if t in unused:
            fields = expected.fields.copy()
            for name in unused[t]:
                del fields[name, "I"]
            expected = replace(expected, fields=fields)
        if expected != host.classes[t]:
            raise ValueError("Resource declaration changed: " + t)
    values = {
        k: v
        for k, v in src.static_ints.items()
        if k[0] in kept and k[1] not in unused.get(k[0], ())
    }
    arrays = {k: v for k, v in src.arrays.items() if k[0] in kept}
    if values != host.static_ints or arrays != host.arrays:
        raise ValueError("Linked resource values changed")
    residue = sorted(t for t in host.type_ids if pending(t))
    if residue or host.modes:
        raise ValueError(
            f"Remaining SDK types or unsupported opcodes: {residue} {host.modes}"
        )
    for t, m, s, _ in host.calls:
        if (t + "->" + m + s).startswith(TELEMETRY) or m.startswith("safedk_"):
            raise ValueError("Remaining reporting or SafeDK call: " + m)
    combined = host_platform(src, api) | lib.classes | host.classes
    unknown = host.targets - combined.keys()
    if unknown:
        raise ValueError("Unresolved host types: " + str(sorted(unknown)[:5]))
    for field, refs in [(False, host.calls), (True, host.used_fields)]:
        for t, m, s, mode in refs:
            if t not in host.classes and t not in HELPERS and t != "Landroid/util/Log;":
                continue
            owner, flags = resolve(combined, t, m, s, field)
            if not owner or bool(flags & STATIC) != (mode if field else mode == 3):
                raise ValueError(f"Unresolved host member: {t}->{m}{s}")
    callback = ("sendAnalytics", "(Ljava/lang/String;Ljava/lang/String;I)V")
    if callback not in host.classes[MAIN].methods or host.classes[MAIN].methods[
        callback
    ] != src.classes[MAIN].methods.get(callback):
        raise ValueError("Missing native callback sendAnalytics")
    verify_calls(src.host_calls, host.host_calls)
    return len(native)
