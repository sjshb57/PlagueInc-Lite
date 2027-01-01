"""Post-assembly checks for JNI, activity launches, resources and game calls."""

from collections import Counter
from dataclasses import replace

from lite.analysis.abi import STATIC, resolve
from lite.analysis.platform import host_platform

from .main_bar import EDITS, HUD
from .offline import PURCHASE, SERVICES, SNAPSHOTS, SOCIAL
from .targets import GAME, HELPERS, HOST, MAIN, TELEMETRY, is_r, pending


def native_methods(index):
    return {
        (t, m, s, f)
        for t, c in index.classes.items()
        if t.startswith(HOST)
        for (m, s), f in c.methods.items()
        if f & 0x100
    }


def service_call(owner, method, target, name):
    if owner == MAIN:
        return (
            method in {"onResume", "onRestorePurchases"}
            and target == PURCHASE
            and name in {"getInstance", "restorePurchases"}
        )
    service = owner.partition("$")[0].removesuffix(";") + ";"
    if service not in SERVICES:
        return False
    if target == service or target.startswith(service[:-1] + "$"):
        return True
    if service == SNAPSHOTS and target == SOCIAL:
        return name == "isSignedIn"
    if not target.startswith(GAME + "jni/"):
        return False
    allowed = {
        PURCHASE: {
            "Main.setIsPremium",
            "Unlocks.addInAppPurchase",
            "Unlocks.refresh",
            "Unlocks.setInAppPurchaseState",
            "Unlocks.unlockRandomGene",
        },
        SOCIAL: {
            "Scoreboard.requestFailure",
            "Scoreboard.requestSuccess",
            "Social.setSignedIn",
            "Social.setAchievement",
            "Social.allAchievementsSet",
            "Settings.getBool",
            "Settings.setBool",
        },
        SNAPSHOTS: {
            "Settings.setString",
            "Settings.getString",
            "Settings.toJson",
            "Settings.setValidation",
            "Settings.registerAndApplyValidators",
        },
    }
    return target.split("/")[-1][:-1] + "." + name in allowed.get(service, ())


def verify_calls(before, after):
    protected = (GAME + "jni/", *(t[:-1] for t in SERVICES))
    # These queries only decide which ad action or label is displayed.
    ad_ui = {
        ("setHudVisibility", "World", "isCureModeActive"),
        ("showRewardAd", "Genes", "getGeneState"),
    }
    redirects = Counter()
    for site, count in (before - after).items():
        owner, method, _, t, m, sig, _ = site
        if m.startswith("safedk_") and "_startActivity" in m:
            if (
                owner == SOCIAL
                and method.startswith("lambda$showSystem")
                and "_startActivityForResult_" in m
            ):
                continue
            (target,) = (
                s[3:]
                for s in before
                if s[:3] == (t, m, sig) and s[4].startswith("startActivity")
            )
            redirects[site[:3] + target] += count
            continue
        if not t.startswith(protected) or (t + "->" + m + sig).startswith(TELEMETRY):
            continue
        if service_call(owner, method, t, m):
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


def check_callbacks(src, host):
    for callback in (
        ("sendAnalytics", "(Ljava/lang/String;Ljava/lang/String;I)V"),
        ("refreshPurchases", "([Ljava/lang/String;)V"),
        ("socialSignIn", "(Z)V"),
        ("loadScores", "(Ljava/lang/String;I)V"),
    ):
        flags = src.classes[MAIN].methods.get(callback)
        if flags is None or host.classes[MAIN].methods.get(callback) != flags:
            raise ValueError("Missing native callback " + callback[0])

    calls = {
        (owner, method, t, name) for owner, method, _, t, name, _, _ in host.host_calls
    }
    for call in (
        (SOCIAL, "signInInteractive", SOCIAL, "onDisconnected"),
        (SOCIAL, "onDisconnected", GAME + "jni/Social;", "setSignedIn"),
        (PURCHASE, "purchase", PURCHASE, "failPendingRequest"),
        (SOCIAL, "isSignedIn", GAME + "SocialService$BoolAction;", "invoke"),
        (SNAPSHOTS, "synchronize", GAME + "Snapshots$OnSync;", "onSync"),
        (SOCIAL, "requestFriendScores", GAME + "jni/Scoreboard;", "requestFailure"),
        (SOCIAL, "requestTopScores", GAME + "jni/Scoreboard;", "requestFailure"),
        (HUD, "onFinishInflate", GAME + "Localization;", "setPremiumUpgradeBanner"),
        (
            GAME + "Localization;",
            "setPremiumUpgradeBanner",
            "Landroid/view/View;",
            "setVisibility",
        ),
    ):
        if call not in calls:
            raise ValueError(f"Missing game callback: {call}")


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
    residue = sorted(
        t for t in host.type_ids if pending(t) or (t.startswith(HOST) and t not in kept)
    )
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
    check_callbacks(src, host)
    verify_calls(src.host_calls, host.host_calls)
    return len(native)
