"""Keep the game's Java entry points and complete unavailable Play services locally."""

from .smali import METHOD, body, ops, position, registers, remove_sequence
from .targets import GAME, PLAY

PURCHASE = GAME + "PurchaseManager;"
SOCIAL = GAME + "SocialService;"
SNAPSHOTS = GAME + "Snapshots;"
AGE = GAME + "AgeGate;"


def purchases(name, method):
    if (
        name
        in {
            "init",
            "getInstance",
            "isPremium",
            "DebugPremium",
            "getCureExpansionID",
            "BeginOutbreakPurchaseUx",
            "addNewPurchaseListener",
            "removeNewPurchaseListener",
            "showErrorDialog",
        }
        or "lambda$failPendingRequest$" in method[0]
    ):
        return method[0]
    lines = ops(method[2])
    if name == "<init>":
        end = position(lines, "->newPurchaseListeners:")
        context = position(lines, "->context:")
        return body(method, [*lines[: end + 1], lines[context], "return-void"])
    if name == "shutdown":
        end = position(lines, "->endConnection()V")
        return body(method, [lines[0], *lines[end + 1 :]])
    if name == "refresh":
        return body(
            method, [".locals 0", lines[position(lines, "->activity:")], "return-void"]
        )
    if name == "getPrice":
        return body(method, [".locals 0", "const/4 p0, 0x0", "return-object p0"])
    if name == "purchase":
        return body(
            method,
            [
                ".locals 0",
                f"invoke-direct {{p0}}, {PURCHASE}->failPendingRequest()V",
                "return-void",
            ],
        )
    if name == "failPendingRequest":
        (start,) = (
            i
            for i, line in enumerate(lines)
            if line.startswith("new-instance ")
            and line.endswith(", Landroid/os/Handler;")
        )
        return body(method, [lines[0], *lines[start:]])
    return ""


def social(name, method):
    if name in {
        "shareToFacebook",
        "shareToTwitter",
        "getFilteredSettings",
        "shouldSkipSettingsKey",
    } or name.startswith("safedk_Context_startActivity_"):
        return method[0]
    lines = ops(method[2])
    if name == "<init>":
        start = position(lines, "PlayGamesSdk;->initialize(")
        return body(method, [*lines[:start], "return-void"])
    if name == "isSignedIn":
        call = position(lines, "SocialService$BoolAction;->invoke(Z)V")
        if (
            lines[call - 1] != "const/4 p0, 0x0"
            or lines[call + 1] != "return-void"
            or registers(lines[call]) != ["p1", "p0"]
        ):
            raise ValueError("Unexpected signed-out callback")
        return body(method, [".locals 0", *lines[call - 1 : call + 2]])
    if name == "signInInteractive":
        return body(
            method,
            [
                ".locals 0",
                f"invoke-direct {{p0}}, {SOCIAL}->onDisconnected()V",
                "return-void",
            ],
        )
    if name == "onDisconnected":
        remove_sequence(
            lines,
            "const/4 v0, 0x0",
            "->achievementsClient:",
            "->leaderboardsClient:",
            "->gameStatsClient:",
        )
        return body(method, lines)
    if name == "didRecentlySignIn":
        return body(method, [".locals 0", "const/4 p0, 0x0", "return p0"])
    if name in {"requestTopScores", "requestFriendScores"}:
        return body(
            method,
            [
                ".locals 1",
                'const-string v0, "offline"',
                f"invoke-static {{p1, v0}}, {GAME}jni/Scoreboard;->requestFailure(Ljava/lang/String;Ljava/lang/String;)V",
                "return-void",
            ],
        )
    if name in {
        "onResume",
        "signInSilently",
        "awardAchievement",
        "recordGameCompleted",
        "recordProgressUpdate",
        "requestAchievements",
        "sendScore",
        "showSystemAchievements",
        "showSystemLeaderboards",
    }:
        return body(method, [".locals 0", "return-void"])
    return ""


def snapshots(name, method):
    if name in {"<init>", "isSuccessStatus"}:
        return method[0]
    if name == "synchronize":
        status = GAME + "Snapshots$SyncStatus;"
        return body(
            method,
            [
                ".locals 0",
                f"sget-object p0, {status}->NOT_SIGNED_IN:{status}",
                f"invoke-interface {{p1, p0}}, {GAME}Snapshots$OnSync;->onSync({status})V",
                "return-void",
            ],
        )
    return ""


def age_signals(name, method):
    if name == "begin":
        lines = ops(method[2])
        i = position(lines, "Landroid/os/Handler;->postDelayed(")
        if not lines[i - 1].startswith("const-wide"):
            raise ValueError("Unexpected age signal timeout")
        # Run the game's unavailable-service callback after activity initialization.
        handler, task, *_ = registers(lines[i])
        return body(
            method,
            [
                *lines[: i - 1],
                f"invoke-virtual {{{handler}, {task}}}, Landroid/os/Handler;->post(Ljava/lang/Runnable;)Z",
                "return-void",
            ],
        )
    if name.startswith(("$r8$", "lambda$")) or name in {
        "createManager",
        "isBlockingStatus",
        "outcomeFor",
        "statusLabel",
    }:
        return ""
    return method[0]


SERVICES = {PURCHASE: purchases, SOCIAL: social, SNAPSHOTS: snapshots, AGE: age_signals}
PURCHASE_FIELDS = {
    "instance",
    "isPremium",
    "newPurchaseListeners",
    "premiumEnabledListener",
    "activity",
    "context",
}


def declarations(t, text):
    header, methods = text.split(".method ", 1)
    keep = []
    for line in header.splitlines():
        if line.startswith((".class ", ".super ", ".source ")):
            keep.append(line)
        elif line.startswith(".field "):
            if (
                t == PURCHASE
                and line.partition(":")[0].split()[-1] not in PURCHASE_FIELDS
            ):
                continue
            if not any(p in line for p in PLAY):
                keep.append(line)
    return "\n".join(keep) + "\n.method " + methods


def prepare(t, text):
    owner = t.removeprefix(GAME)[:-1]
    if owner == "Security" or owner.startswith(("AgeGate$$", "SocialService$$")):
        return None
    if owner.startswith("Snapshots$") and owner not in {
        "Snapshots$OnSync",
        "Snapshots$SyncStatus",
    }:
        return None
    if (
        owner.startswith("PurchaseManager$")
        and owner
        not in {
            "PurchaseManager$NewPurchaseListener",
            "PurchaseManager$PremiumEnabledListener",
        }
        and not (
            ".implements Ljava/lang/Runnable;" in text
            and f"constructor <init>({PURCHASE})V" in text
        )
    ):
        return None
    if owner.startswith(("MainActivity$$", "menu/GameFinishMenu$$")) and any(
        p in text for p in PLAY
    ):
        return None
    adapter = SERVICES.get(t)
    if not adapter:
        return text
    if t in (PURCHASE, SOCIAL):
        text = declarations(t, text)
    return METHOD.sub(lambda m: adapter(m[1].partition("(")[0], m), text)


def detach(owner, sig, lines):
    if owner == "MainActivity":
        if sig == "onRestorePurchases()V":
            lines[:] = [".locals 0", "return-void"]
        if sig == "onResume()V":
            remove_sequence(
                lines,
                PURCHASE + "->getInstance()",
                "move-result-object ",
                '"MainActivity::onResume()"',
                "const/4 ",
                PURCHASE + "->restorePurchases(",
            )
    if owner == "menu/GameFinishMenu" and sig == "onShowPage(I)V":
        i = position(lines, "ReviewManagerFactory;->create(")
        if "->getContext()" not in lines[i - 2] or not lines[i - 1].startswith(
            "move-result-object "
        ):
            raise ValueError("Unexpected review context")
        remove_sequence(
            lines,
            "ReviewManagerFactory;->create(",
            "move-result-object ",
            "->requestReviewFlow()",
            "move-result-object ",
            "new-instance ",
            "-><init>(",
            "->addOnCompleteListener(",
        )
        del lines[i - 2 : i]


BUTTONS = (
    "R$id;->restore_purchases:I",
    "R$id;->restore_progress:I",
    "R$id;->google_signin_button:I",
)


def hide_buttons(lines):
    for i, line in enumerate(lines):
        if not line.endswith(BUTTONS):
            continue
        if "->setupButton(ILandroid/view/View$OnClickListener;)V" in lines[i + 3]:
            view, key, listener = registers(lines[i + 3])
            if (
                not line.startswith(f"sget {key}, ")
                or not lines[i + 1].startswith(f"new-instance {listener}, ")
                or "-><init>(" not in lines[i + 2]
                or registers(lines[i + 2]) != [listener, view]
            ):
                raise ValueError("Unexpected Play button setup")
            lines[i + 1 : i + 4] = [
                f"invoke-virtual {{{view}, {key}}}, Landroid/view/View;->findViewById(I)Landroid/view/View;",
                f"move-result-object {key}",
                f"const/16 {listener}, 0x8",
                f"invoke-virtual {{{key}, {listener}}}, Landroid/view/View;->setVisibility(I)V",
            ]
        elif "->findViewById(" in lines[i + 1] and "->restore_purchases:" in line:
            if "->setVisibility(I)V" not in lines[i + 4]:
                raise ValueError("Unexpected restore visibility")
            reg = registers(lines[i + 4])[1]
            if lines[i + 3] == f"const/4 {reg}, 0x0":
                lines[i + 3] = f"const/16 {reg}, 0x8"
        elif (
            "->google_signin_button:" in line
            and "->findViewById(" in lines[i + 1]
            and lines[i + 3].startswith("if-eqz ")
        ):
            j = next(
                j for j in range(i + 3, len(lines)) if "->setVisibility(I)V" in lines[j]
            )
            reg = registers(lines[j])[1]
            if (
                not lines[j - 1].startswith(":")
                or not lines[j - 2].startswith((f"const/4 {reg}, ", f"move {reg}, "))
                or lines[j - 5] != f"const/16 {reg}, 0x8"
            ):
                raise ValueError("Unexpected sign-in visibility")
            lines[j - 2] = lines[j - 5]
