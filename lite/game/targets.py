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
STATS = GAME + "Analytics;"
ERROR = "Lcom/google/android/ump/FormError;"
CRASH = GAME + "CrashReporting;"
REWARD = AD + "->showRewardAd("
TELEMETRY = (
    GAME + "jni/AnalyticsUnified;->",
    GAME + "jni/GameSetup;->trialPopupAnalytics(",
    GAME + "jni/GameSetup;->bonusPopupAnalytics(",
)

REMOVED = {name[:-1] for name in (AD, CMP, STATS, CRASH, GAME + "VideoAdController;")}
SEPARATE = (
    "Lcom/applovin/",
    "Lcom/safedk/",
    "Lio/sentry/",
    "Lcom/google/android/ump/",
    "Lcom/bytedance/",
    "Lcom/bykv/",
    "Lcom/pgl/",
    "Lcom/apm/insight/",
    "Lcom/digitalturbine/",
    "Lcom/google/android/gms/internal/ads/",
    "Lcom/google/android/gms/internal/consent_sdk/",
    "Lcom/google/android/gms/ads_identifier/",
    "Lcom/google/android/gms/measurement/",
    "Lcom/google/android/gms/internal/measurement/",
    "Lcom/mbridge/",
    "Lcom/inmobi/",
    "Lcom/unity3d/",
    "Lcom/chartboost/",
    "Lcom/fyber/",
    "Lcom/vungle/",
    "Lcom/facebook/ads/",
    "Lcom/google/android/gms/ads/",
    "Lcom/iab/omid/",
    "Lcom/tiktok/",
    "Lcom/google/firebase/analytics/",
    "Lcom/google/firebase/crashlytics/",
)


def is_game(t):
    return t.startswith(HOST) and t.partition("$")[0].removesuffix(";") not in REMOVED


def is_external(t):
    return t not in HELPERS and not t.startswith(HOST) and not t.startswith(SEPARATE)


def pending(t):
    return t.startswith(SEPARATE) or (t.startswith(GAME) and not is_game(t))


def is_r(t):
    return "/R$" in t or t.endswith("/R;")
