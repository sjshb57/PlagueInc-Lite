package app.sjshb57.patches.plagueinc.cleanup

private const val ARM64 = "lib/arm64-v8a"
internal const val GAME_LIB = "$ARM64/libPlagueIncAndroidNative.so"
internal val sentryLibraries = setOf("$ARM64/libsentry.so", "$ARM64/libsentry-android.so")

internal val sdkLibraries = sentryLibraries + listOf(
    "apminsighta", "apminsightb", "applovin-native-crash-reporter",
    "buffer_pgl", "file_lock_pgl", "nms", "pglarmor", "tt_ugen_layout", "unitycoherencenative",
).map { "$ARM64/lib$it.so" }

internal fun checkLibraries(paths: Collection<String>) {
    require(
        paths.filter { it.endsWith("/libPlagueIncAndroidNative.so") } == listOf(GAME_LIB) &&
            "$ARM64/libc++_shared.so" in paths
    ) { "Requires a single APK with the arm64 game library and libc++_shared.so" }
}

private val rootMetadata = setOf(
    "DebugProbesKt.bin",
    "age-signals.properties",
    "androidsupportmultidexversion.txt",
    "billing.properties",
    "core-common.properties",
    "firebase-encoders-json.properties",
    "firebase-encoders-proto.properties",
    "firebase-encoders.properties",
    "hsdp.properties",
    "play-services-ads-api.properties",
    "play-services-ads-identifier.properties",
    "play-services-ads.properties",
    "play-services-appset.properties",
    "play-services-base.properties",
    "play-services-basement.properties",
    "play-services-cronet.properties",
    "play-services-games-v2.properties",
    "play-services-location.properties",
    "play-services-measurement-base.properties",
    "play-services-measurement-sdk-api.properties",
    "play-services-places-placereport.properties",
    "play-services-tasks.properties",
    "review.properties",
    "stamp-cert-sha256",
    "transport-api.properties",
    "transport-backend-cct.properties",
    "transport-runtime.properties",
    "user-messaging-platform.properties",
)

private val sdkMetadata = setOf(
    "META-INF/androidx.legacy_legacy-support-core-utils.version",
    "META-INF/androidx.profileinstaller_profileinstaller.version",
    "META-INF/androidx.privacysandbox.ads_ads-adservices.version",
    "META-INF/androidx.privacysandbox.ads_ads-adservices-java.version",
    "META-INF/native-image/io.sentry/sentry/native-image.properties",
    "META-INF/com/chartboost/sdk/verification.properties",
    "META-INF/com/pangle/global/pag-sdk/verification.properties",
    "com/applovin/shadow/okhttp3/internal/publicsuffix/publicsuffixes.gz",
)

internal fun discardFile(path: String): Boolean =
    path in rootMetadata || path in sdkMetadata ||
        path.startsWith("assets/ad-viewer/") || path.startsWith("assets/audience_network/") ||
        (path.startsWith("META-INF/com/applovin/mediation/") && path.endsWith("/verification.properties"))

internal val manifestContainers = setOf("queries", "application", "provider")

private val permissions = setOf(
    "com.google.android.gms.permission.AD_ID", "com.amazon.privacypass.ATTEST",
    "com.android.vending.BILLING", "com.android.vending.CHECK_LICENSE",
    "android.permission.ACCESS_ADSERVICES_TOPICS", "android.permission.ACCESS_ADSERVICES_ATTRIBUTION",
    "android.permission.ACCESS_ADSERVICES_AD_ID",
    "android.permission.ACCESS_WIFI_STATE", "android.permission.FOREGROUND_SERVICE",
    "android.permission.WAKE_LOCK", "android.permission.VIBRATE",
)

private val packages = setOf(
    "com.ndemiccreations.scenariocreator", "com.ndemiccreations.afterinc",
    "com.ndemiccreations.rebelinc", "com.ndemiccreations.plague_tbg",
    "com.android.vending", "com.google.market", "com.amazon.venezia", "com.sec.android.app.samsungapps",
    "com.xiaomi.market", "com.huawei.appmarket", "com.oppo.market", "com.bbk.appstore",
    "com.topjohnwu.magisk", "eu.chainfire.supersu", "com.noshufou.android.su",
    "com.koushikdutta.superuser", "com.thirdparty.superuser",
)

private val unusedActions = setOf(
    "com.digitalturbine.ignite.cl.IgniteRemoteService", "com.attribution.REFERRAL_PROVIDER",
    "androidx.browser.customtabs.CustomTabsService", "android.support.customtabs.action.CustomTabsService",
    "android.intent.action.INSERT", "android.intent.action.DIAL",
    "com.android.vending.billing.InAppBillingService.BIND",
    "com.google.android.apps.play.billingtestcompanion.BillingOverrideService.BIND",
)

private val sdkPrefixes = listOf(
    "androidx.work.", "com.applovin.", "com.bytedance.", "com.chartboost.sdk.",
    "com.facebook.ads.", "com.fyber.", "com.google.android.datatransport.",
    "com.google.android.gms.ads.", "com.inmobi.ads.", "com.mbridge.msdk.",
    "com.unity3d.", "com.vungle.ads.", "io.sentry.",
)

private val declarations = setOf(
    "androidx.profileinstaller.ProfileInstallReceiver",
    "androidx.room.MultiInstanceInvalidationService", "android.ext.adservices",
    "com.amazon.privacypass", "applovin.sdk.key", "com.google.android.play.billingclient.version",
    "com.android.billingclient.api.ProxyBillingActivity", "com.android.billingclient.api.ProxyBillingActivityV2",
    "com.google.android.gms.common.api.GoogleApiActivity", "com.google.android.play.core.hsdp.service.HsdpShimActivity",
    "com.google.android.play.core.common.PlayCoreDialogWrapperActivity", "com.android.stamp.source",
    "com.android.stamp.type", "com.android.vending.splits", "com.android.vending.derived.apk.id",
    "com.android.dynamic.apk.fused.modules",
)

internal fun discard(parent: String, tag: String, name: String, scheme: String? = null): Boolean = when (parent) {
    "manifest" -> tag == "uses-permission" && name in permissions
    "queries" -> (tag == "package" && name in packages) ||
        (tag == "intent" && (name in unusedActions || (name == "android.intent.action.VIEW" && scheme == "sms")))
    "application" -> name in declarations || sdkPrefixes.any(name::startsWith)
    "provider" -> tag == "meta-data" && (name == "androidx.work.WorkManagerInitializer" ||
        name == "androidx.profileinstaller.ProfileInstallerInitializer" ||
        name == "com.unity3d.services.core.configuration.AdsSdkInitializer")
    else -> false
}
