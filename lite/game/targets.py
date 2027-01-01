"""Descriptors used by the dependency builder, game edits and final checks."""

GAME = "Lcom/miniclip/plagueinc/"
SUPPORT = "Lcom/ndemiccreations/supportnexus/"
HELP_DESK = SUPPORT + "HelpDeskActivity;"
HOST = (GAME, SUPPORT)
# SupportNexus records call these desugared helpers from the input DEX.
HELPERS = {
    "Lcom/android/tools/r8/RecordTag;",
    "Lkotlin/UByte$$ExternalSyntheticBackport0;",
}

NAV = GAME + "menu/NavigationHandler;"
MAIN = GAME + "MainActivity;"
AD = GAME + "AdController;"
CMP = GAME + "CmpController;"
COMMS = GAME + "NdemicComms;"
ICONS = "Llite/ScenarioIcons;"
PICASSO = "Lcom/squareup/picasso/"
TRANSFORM = GAME + "RoundedCornerTransform;"
STATS = GAME + "Analytics;"
ERROR = "Lcom/google/android/ump/FormError;"
CRASH = GAME + "CrashReporting;"
REWARD = AD + "->showRewardAd("
TELEMETRY = (
    GAME + "jni/AnalyticsUnified;->",
    GAME + "jni/GameSetup;->trialPopupAnalytics(",
    GAME + "jni/GameSetup;->bonusPopupAnalytics(",
)

REMOVED = {
    name[:-1]
    for name in (
        AD,
        CMP,
        STATS,
        CRASH,
        COMMS,
        GAME + "VideoAdController;",
        TRANSFORM,
    )
}
PLAY = (
    "Lcom/android/billingclient/",
    "Lcom/google/android/gms/",
    "Lcom/google/android/play/",
    "Lcom/google/android/datatransport/",
    "Lcom/google/firebase/",
)
SEPARATE = (
    *PLAY,
    PICASSO,
    "Lokhttp3/",
    "Lokio/",
    "Landroidx/exifinterface/",
    "Lcom/applovin/",
    "Lcom/safedk/",
    "Lio/sentry/",
    "Lcom/google/android/ump/",
    "Lcom/bytedance/",
    "Lcom/bykv/",
    "Lcom/pgl/",
    "Lcom/apm/insight/",
    "Lcom/digitalturbine/",
    "Lcom/mbridge/",
    "Lcom/inmobi/",
    "Lcom/unity3d/",
    "Lcom/chartboost/",
    "Lcom/fyber/",
    "Lcom/vungle/",
    "Lcom/facebook/ads/",
    "Lcom/iab/omid/",
    "Lcom/tiktok/",
)


def is_game(t):
    return t.startswith(HOST) and t.partition("$")[0].removesuffix(";") not in REMOVED


def is_external(t):
    return t not in HELPERS and not t.startswith(HOST) and not t.startswith(SEPARATE)


def pending(t):
    return t.startswith(SEPARATE) or (t.startswith(GAME) and not is_game(t))


def is_r(t):
    return "/R$" in t or t.endswith("/R;")
