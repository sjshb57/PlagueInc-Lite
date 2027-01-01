"""Game-side edits. Match method signatures and operations, never DEX offsets."""

from . import network, offline
from .main_bar import EDITS
from .smali import (
    METHOD,
    application,
    body,
    launchers,
    ops,
    position,
    registers,
    remove_sequence,
)
from .targets import (
    AD,
    CMP,
    COMMS,
    CRASH,
    ERROR,
    GAME,
    MAIN,
    NAV,
    PLAY,
    REWARD,
    SEPARATE,
    STATS,
    TELEMETRY,
)

CONTROLLER_GETTERS = {"getAdController()" + AD, "getConsentController()" + CMP}
REMOVED_METHODS = {
    "MainActivity": {"".join(network.RESPONSE)},
    "menu/SettingsMenu": {"ShowConsentForm()V"},
    "menu/GenesMenu": {"showRewardAd()V", "showTryForFreePopup()V"},
    "menu/CureInfoMenu": {"prepareAd(Landroid/view/View;)V"},
}
EDIT_MARKERS = (
    "safedk_",
    *PLAY,
    "->restorePurchases(",
    *offline.BUTTONS,
    AD,
    CMP,
    STATS,
    CRASH,
    *TELEMETRY,
    "->ShowConsentForm()",
    "->prepareAd(",
    "->showTryForFreePopup()",
    "->showRewardAd(",
    "Lcom/applovin/",
    "->getOutbreakAdPopupButton1()",
    "->try_by_advert:",
)


def remove_analytics(lines):
    # The native mission handler still expects the local ID after Analytics is removed.
    ctor = STATS + "-><init>(Landroid/content/Context;Ljava/lang/String;)V"
    instance, context, uid = registers(lines[position(lines, ctor)])
    handler = position(lines, "->setMissionPostHandler(")
    activity, result = registers(lines[handler])
    if (
        uid in (instance, context)
        or not lines[handler].startswith("invoke-static ")
        or lines[handler - 1] != f"move-result-object {result}"
    ):
        raise ValueError("Review mission UID lifetime")
    target = lines[handler].split("}, ")[1]
    start = remove_sequence(
        lines,
        f"new-instance {instance}, {STATS}",
        "->getApplicationContext()",
        f"move-result-object {context}",
        ctor,
        "->analytics:" + STATS,
        STATS + "->GetUid()",
        f"move-result-object {result}",
        lines[handler],
    )
    lines.insert(start, f"invoke-static {{{activity}, {uid}}}, " + target)


def main_activity(sig, lines):
    if sig == "onCreate(Landroid/os/Bundle;)V":
        remove_sequence(
            lines,
            allocation(lines, CMP),
            CMP + "-><init>(Landroid/app/Activity;)V",
            "->cmpConsent:" + CMP,
        )
        network.remove_comms(lines)
        remove_analytics(lines)
    elif sig == "splashScreenComplete()V":
        remove_sequence(
            lines,
            allocation(lines, AD),
            "->cmpConsent:" + CMP,
            AD + "-><init>(",
            "->adController:" + AD,
        )
    elif sig == "showFrontend()V":
        remove_sequence(lines, "->adController:" + AD, "if-eqz ", AD + "->hideAds()V")
    elif sig == "updateNetworkConnectivity()V":
        remove_sequence(
            lines,
            "->analytics:" + STATS,
            STATS + "->setNetworkConnectivity(Z)V",
            "if-eqz ",
            "->cmpConsent:" + CMP,
            CMP + "->retryIfFailed()V",
        )
    elif sig == "sendAnalytics(Ljava/lang/String;Ljava/lang/String;I)V":
        remove_sequence(lines, "->analytics:" + STATS, STATS + "->SendUrl(")


def allocation(lines, t):
    (line,) = (
        s for s in lines if s.startswith("new-instance ") and s.endswith(", " + t)
    )
    return line


def navigation(lines):
    sites = [
        i
        for i, s in enumerate(lines)
        if NAV + "->getAdController()" in s or NAV + "->getConsentController()" in s
    ]
    for i in reversed(sites):
        if (
            i < 2
            or "->getNavigationHandler()" not in lines[i - 2]
            or not lines[i - 1].startswith("move-result-object ")
        ):
            raise ValueError("Unexpected navigation controller source")
        j = i + 1
        if lines[j].startswith("move-result-object "):
            j += 1
            if not any(
                AD + "->" + name + "()V" in lines[j]
                for name in (
                    "preLoadRewardAd",
                    "cancelRewardAd",
                    "hideAds",
                    "showAds",
                    "onGameSessionStarted",
                    "onGameSessionEnded",
                )
            ):
                raise ValueError("Unsupported use of ad controller: " + lines[j])
            j += 1
        del lines[i - 2 : j]


def replace_button(lines, token):
    i = position(lines, token)
    op = lines[i]
    reg = op.split(" ")[1].rstrip(",")
    if op.startswith("invoke-static ") and lines[i + 1].startswith(
        "move-result-object "
    ):
        reg = lines.pop(i + 1).split()[1]
    elif not op.startswith("const-string "):
        raise ValueError("Unexpected ad button source")
    if not any(
        "->setButtons(Ljava/lang/String;Ljava/lang/String;)V" in s
        and reg in registers(s)[1:]
        for s in lines[i + 1 :]
    ):
        raise ValueError("Ad button no longer uses Popup.setButtons")
    lines[i] = f"const/4 {reg}, 0x0"


def menu(owner, sig, lines):
    if owner == "menu/SettingsMenu" and sig == "refreshSettings()V":
        i = position(lines, "->isPrivacyOptionsRequired()Z")
        target = lines[i + 2].split(", ")[-1]
        if (
            not lines[i + 2].startswith("if-eqz ")
            or "->privacy_settings:I" not in lines[lines.index(target) + 1]
        ):
            raise ValueError("Unknown consent visibility branch")
        start = position(lines, "->getNavigationHandler()")
        lines[start : lines.index(target) + 1] = []
    if owner == "menu/MainMenu" and sig == "showAdsDebugPopup()V":
        replace_button(lines, 'Debugger"')
    if owner == "menu/MainMenu" and any(
        "Lcom/applovin/sdk/AppLovinSdk;" in s for s in lines
    ):
        start = position(lines, "->BUTTON2:")
        end = position(lines, "->showMediationDebugger()V")
        if "->purchase(" not in "\n".join(lines[:start]) or not lines[
            end + 1
        ].startswith(":"):
            raise ValueError("Unexpected debugger callback")
        del lines[start : end + 1]
    # The failure callback can also start an outbreak.
    if owner == "menu/LoadoutMenu$ThreeButton":
        if any("->getOutbreakAdPopupButton1()" in s for s in lines):
            replace_button(lines, "->getOutbreakAdPopupButton1()")
        if any(REWARD in s for s in lines):
            start = position(lines, "->BUTTON1:")
            end = position(lines, "->BUTTON2:")
            if not start < position(lines, REWARD) < end or not any(
                "->BeginOutbreakPurchaseUx()" in s for s in lines[end:]
            ):
                raise ValueError("Unexpected outbreak callback")
            del lines[start:end]
    if (
        owner == "menu/CureInfoMenu"
        and sig == "showCurePaidPopup(Landroid/view/View;)V"
    ):
        i = position(lines, "->try_by_advert:I")
        premium = position(lines, "->isPremium()Z")
        reg = lines[premium + 1].split()[-1]
        branch = next(
            j
            for j, s in enumerate(lines[:i])
            if j > premium and s.startswith(f"if-eqz {reg}, ")
        )
        start = lines.index(lines[branch].split(", ")[1])
        if (
            not branch < start < i
            or not any("->one_more_play:I" in s for s in lines[branch:start])
            or not any("->watch_ad_and_play:I" in s for s in lines[i:])
        ):
            raise ValueError("Unexpected Cure trial dialog")
        lines[start + 1 :] = [
            f"invoke-direct {{p0}}, {GAME}{owner};->showAdFailedPopup()V",
            "return-void",
        ]
    if sig == "setHudVisibility(I)V" and any(AD + "->showAds()" in s for s in lines):
        end = position(lines, "->getParent()")
        if any(
            s.startswith("invoke-")
            and not any(
                t in s
                for t in (
                    "->isCureModeActive()",
                    "->getNavigationHandler()",
                    "->getAdController()",
                    AD + "->",
                )
            )
            for s in lines[:end]
        ):
            raise ValueError("Unexpected HUD behavior")
        if not lines[0].startswith(".locals "):
            raise ValueError("Missing HUD locals")
        lines[1:end] = []
    navigation(lines)


def clean_calls(t, owner, lines, wrappers, counts):
    result = []
    for line in lines:
        if line.startswith("invoke-static "):
            dest = line.split("}, ", 1)[1]
            if dest.startswith((CRASH + "->", *TELEMETRY)):
                if not dest.endswith(")V"):
                    raise ValueError("Expected void telemetry method")
                counts["report_calls_removed"] += 1
                continue
            if dest.startswith(t + "->safedk_"):
                target = wrappers[dest.split("->")[1]]
                regs = registers(line)
                label = f":lite_skip_{len(result)}"
                result.extend(
                    [
                        f"if-eqz {regs[1]}, {label}",
                        line.split("}, ")[0].replace("invoke-static", "invoke-virtual")
                        + "}, "
                        + target,
                        label,
                    ]
                )
                counts["launches_restored"] += 1
                continue
        if owner == "menu/SettingsMenu" and "->ShowConsentForm()V" in line:
            continue
        if owner == "menu/CureInfoMenu" and "->prepareAd(" in line:
            continue
        if owner == "menu/GenesMenu":
            line = line.replace(
                "->showRewardAd()V", "->showGenesLockedPopup()V"
            ).replace("->showTryForFreePopup()V", "->showGenesLockedPopup()V")
        result.append(line)
    return result


def rewrite(t, text, counts):
    owner = t.removeprefix(GAME)[:-1]
    if (
        any(
            ".implements " + iface in text
            for iface in (CMP[:-1] + "$OnError;", network.CALLBACK)
        )
        and "synthetic " in text.splitlines()[0]
    ):
        return None
    if owner == "PlagueApplication":
        text = application(text)
    if t == MAIN:
        text = "\n".join(
            line
            for line in text.split("\n")
            if line != ".implements " + network.CALLBACK
            and not (
                line.startswith(".field ")
                and line.partition(":")[2] in (AD, CMP, COMMS, STATS)
            )
        )
    if owner == "Log":
        text = text.replace(
            "Lio/sentry/android/core/SentryLogcatAdapter;->", "Landroid/util/Log;->"
        )
    text = offline.prepare(t, text)
    if text is None:
        return None
    wrappers = launchers(text)
    removed = REMOVED_METHODS.get(owner, ())

    def method(m):
        sig = m[1]
        if sig in wrappers or sig in CONTROLLER_GETTERS or sig in removed:
            return ""
        if owner == "menu/SettingsMenu" and ERROR in sig:
            return ""
        if owner in ("MainActivity", "menu/GameFinishMenu") and any(
            p in sig for p in PLAY
        ):
            return ""
        if t == MAIN:
            if sig == "".join(network.POST):
                return body(m, [".locals 0", "return-void"])
            if sig.startswith("lambda$onResponse$") or (
                sig.startswith("$r8$lambda$") and "->lambda$onResponse$" in m[2]
            ):
                return ""
        if t == network.SCENARIO and sig == network.LOAD_ICON:
            lines = ops(m[2])
            network.load_icon(lines)
            return body(m, lines)
        edit = EDITS.get((owner, sig))
        if not edit and not any(token in m[0] for token in EDIT_MARKERS):
            return m[0]
        original = ops(m[2])
        lines = original.copy()
        offline.detach(owner, sig, lines)
        if any(key in m[2] for key in offline.BUTTONS):
            offline.hide_buttons(lines)
        if edit:
            edit(lines)
        if owner == "MainActivity":
            main_activity(sig, lines)
        if owner.startswith(("menu/", "widget/")):
            menu(owner, sig, lines)
        result = clean_calls(t, owner, lines, wrappers, counts)
        if result == original:
            return m[0]
        return body(m, result)

    out = METHOD.sub(method, text)
    if "safedk" in out.lower() or any(p in out for p in SEPARATE):
        raise ValueError("SDK reference remains in " + t)
    return out
