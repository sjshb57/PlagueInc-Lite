"""Game-side edits. Match method signatures and operations, never DEX offsets."""

import re

from dexscan import GAME, SEPARATE, is_game

METHOD = re.compile(
    r"^\.method [^\n]*?([^\s]+\([^\n]*)\n(.*?)^\.end method", re.MULTILINE | re.DOTALL
)
NAV = GAME + "menu/NavigationHandler;"
MAIN = GAME + "MainActivity;"
AD = GAME + "AdController;"
CMP = GAME + "CmpController;"
STATS = GAME + "Analytics;"
ERROR = "Lcom/google/android/ump/FormError;"
CRASH = GAME + "CrashReporting;"
REWARD = AD + "->showRewardAd("
TELEMETRY = (
    GAME + "jni/AnalyticsUnified;->",
    GAME + "jni/GameSetup;->trialPopupAnalytics(",
    GAME + "jni/GameSetup;->bonusPopupAnalytics(",
)
LAUNCH = re.compile(
    r"(L[^;]+;)->(startActivity(?:ForResult)?)(\(Landroid/content/Intent;I?\)V)"
)


def ops(body):
    return [
        s.strip()
        for s in body.splitlines()
        if s.strip() and not s.strip().startswith((".line ", "#"))
    ]


def registers(line):
    return line.split("{", 1)[1].split("}", 1)[0].split(", ")


def position(lines, token):
    found = [i for i, s in enumerate(lines) if token in s]
    if len(found) != 1:
        raise ValueError(f"Ambiguous or missing instruction: {token}")
    return found[0]


def remove_sequence(lines, *tokens):
    """Only remove adjacent instructions. A new branch, label or call stops the edit."""
    i = position(lines, tokens[0])
    if not all(
        i + j < len(lines) and token in lines[i + j] for j, token in enumerate(tokens)
    ):
        raise ValueError("Changed instruction sequence at " + tokens[0])
    del lines[i : i + len(tokens)]
    return i


def launchers(text):
    targets = {}
    for m in METHOD.finditer(text):
        sig = m[1]
        if not sig.startswith("safedk_") or "_onCreate_" in sig:
            continue
        body = ops(m[2])
        (call,) = (
            s
            for s in body
            if s.startswith("invoke-virtual ") and "->startActivity" in s
        )
        target = call.split("}, ", 1)[1]
        match = LAUNCH.fullmatch(target)
        expected = ["p0", "p1"] + (["p2"] if "ForResult" in target else [])
        if (
            not match
            or registers(call) != expected
            or not sig.endswith("(" + match[1] + match[3][1:])
            or not any(s.startswith("if-nez p1,") for s in body)
            or any(s.startswith(("iput", "sput", "aput", "throw")) for s in body)
            or any(
                "invoke-" in s and s != call and "Lcom/safedk/" not in s for s in body
            )
        ):
            raise ValueError("Unknown SafeDK wrapper " + sig)
        targets[sig] = target
    return targets


def application(text):
    # Recover the original method behind the instrumented entry point.
    inner = [
        m
        for m in METHOD.finditer(text)
        if m[1].startswith("safedk_") and "_onCreate_" in m[1]
    ]
    if not inner:
        return text
    (original,) = inner
    body = original[2]
    if "Landroid/app/Application;->onCreate()V" not in body:
        raise ValueError("Missing Application.onCreate")

    def restore(m):
        if m[1] == original[1]:
            return ""
        if m[1] != "onCreate()V":
            return m[0]
        if "->" + original[1] not in m[2] or any(
            "invoke-" in s and "Lcom/safedk/" not in s and original[1] not in s
            for s in ops(m[2])
        ):
            raise ValueError("Unexpected application initialization")
        return (
            m[0].split("\n", 1)[0]
            + "\n"
            + re.sub(r"(?m)^ +\.param p0,.*\n", "", body)
            + ".end method"
        )

    return METHOD.sub(restore, text)


def main_activity(sig, lines):
    if sig == "onCreate(Landroid/os/Bundle;)V":
        remove_sequence(
            lines,
            allocation(lines, CMP),
            CMP + "-><init>(Landroid/app/Activity;)V",
            "->cmpConsent:" + CMP,
        )
        init = lines[
            position(
                lines, STATS + "-><init>(Landroid/content/Context;Ljava/lang/String;)V"
            )
        ]
        instance, context, uid = registers(init)
        getter = position(lines, STATS + "->GetUid()")
        uid_result = lines[getter + 1].split()[-1]
        start = remove_sequence(
            lines,
            allocation(lines, STATS),
            "->getApplicationContext()",
            "move-result-object ",
            STATS + "-><init>(",
            "->analytics:" + STATS,
            STATS + "->GetUid()",
            "move-result-object ",
        )
        i = position(lines, "->setMissionPostHandler(")
        if (
            i == start
            and lines[i].startswith("invoke-static ")
            and uid not in (instance, context)
            and registers(lines[i])[-1] == uid_result
        ):
            activity, _ = registers(lines[i])
            lines[i] = (
                f"invoke-static {{{activity}, {uid}}}, " + lines[i].split("}, ")[1]
            )
        else:
            raise ValueError("Review mission UID lifetime")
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
    # Outbreak can continue even from its failure callback. Remove that entire button path.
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


def rewrite(t, text, counts):
    if not is_game(t):
        if t == STATS:
            # Bypass the reporting object only when its getter is still a direct UID pass-through.
            methods = {m[1]: ops(m[2]) for m in METHOD.finditer(text)}
            ctor = methods["<init>(Landroid/content/Context;Ljava/lang/String;)V"]
            getter = methods["GetUid()Ljava/lang/String;"]
            store = ctor[position(ctor, "->uid:Ljava/lang/String;")]
            load = getter[position(getter, "->uid:Ljava/lang/String;")]
            if (
                not store.startswith("iput-object p2, p0, ")
                or not load.startswith("iget-object ")
                or getter[-1] != "return-object " + load.split()[1].rstrip(",")
                or any(s.startswith("invoke-") for s in getter)
            ):
                raise ValueError("Review analytics UID handling")
        return None
    owner = t[len(GAME) : -1]
    if (
        ".implements " + CMP[:-1] + "$OnError;" in text
        and "synthetic " in text.splitlines()[0]
    ):
        return None
    if owner == "PlagueApplication":
        text = application(text)
    if owner == "MainActivity":
        text = re.sub(
            r"(?m)^\.field .*:(?:" + "|".join(map(re.escape, (AD, CMP, STATS))) + r")$",
            "",
            text,
        )
    if owner == "Log":
        text = text.replace(
            "Lio/sentry/android/core/SentryLogcatAdapter;->", "Landroid/util/Log;->"
        )
    wrappers = launchers(text)

    def method(m):
        sig = m[1]
        if sig in wrappers or sig in {
            "getAdController()" + AD,
            "getConsentController()" + CMP,
        }:
            return ""
        if owner == "menu/SettingsMenu" and (
            ERROR in sig or sig == "ShowConsentForm()V"
        ):
            return ""
        if owner == "menu/GenesMenu" and sig in (
            "showRewardAd()V",
            "showTryForFreePopup()V",
        ):
            return ""
        if owner == "menu/CureInfoMenu" and sig == "prepareAd(Landroid/view/View;)V":
            return ""
        if not any(
            word in m[0]
            for word in (
                "safedk_",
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
        ):
            return m[0]
        lines = ops(m[2])
        if owner == "MainActivity":
            main_activity(sig, lines)
        if owner.startswith(("menu/", "widget/")):
            menu(owner, sig, lines)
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
                            line.split("}, ")[0].replace(
                                "invoke-static", "invoke-virtual"
                            )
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
        return (
            m[0].split("\n", 1)[0]
            + "\n"
            + "".join("    " + s + "\n" for s in result)
            + ".end method"
        )

    out = METHOD.sub(method, text)
    if "safedk" in out.lower() or any(p in out for p in SEPARATE):
        raise ValueError("SDK reference remains in " + t)
    return out
