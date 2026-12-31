import app.sjshb57.patches.plagueinc.cleanup.GAME_LIB
import app.sjshb57.patches.plagueinc.cleanup.NativeSentry
import app.sjshb57.patches.plagueinc.cleanup.checkLibraries
import app.sjshb57.patches.plagueinc.cleanup.checkTarget
import app.sjshb57.patches.plagueinc.cleanup.discard
import app.sjshb57.patches.plagueinc.cleanup.discardFile
import app.sjshb57.patches.plagueinc.cleanup.sdkLibraries
import app.sjshb57.patches.plagueinc.cleanup.sentryLibraries
import java.nio.ByteBuffer
import java.nio.ByteOrder

fun main() {
    val pkg = "com.miniclip.plagueinc"
    checkTarget(pkg, "1.28.3", 185279581)
    check(runCatching { checkTarget("com.example", "1.28.3", 185279581) }.isFailure)
    check(runCatching { checkTarget(pkg, "1.28.3", 1) }.isFailure)
    check(runCatching { checkTarget(pkg, "1.28.4", 185279581) }.isFailure)

    val runtime = "lib/arm64-v8a/libc++_shared.so"
    val required = listOf(GAME_LIB, runtime)
    checkLibraries(required)
    check(runCatching { checkLibraries(listOf(GAME_LIB)) }.isFailure)
    check(runCatching { checkLibraries(required + "lib/x86/libPlagueIncAndroidNative.so") }.isFailure)
    check(runCatching { NativeSentry(ByteArray(0)) }.exceptionOrNull() is IllegalArgumentException)
    val truncated = ByteBuffer.allocate(64).order(ByteOrder.LITTLE_ENDIAN)
        .putInt(0, 0x464c457f).putInt(4, 0x0102).putInt(16, 0xb70003)
        .putLong(40, 64).putShort(58, 64).putShort(60, 2).putShort(62, 1)
    check(runCatching { NativeSentry(truncated.array()) }.exceptionOrNull() is IllegalArgumentException)
    check(sdkLibraries.containsAll(sentryLibraries))
    check("lib/arm64-v8a/libnms.so" in sdkLibraries)
    check(required.none { it in sdkLibraries })
    check("assets/libnms.so" !in sdkLibraries && "lib/arm64-v8a/libfuture.so" !in sdkLibraries)

    check(discardFile("assets/ad-viewer/js/index.js"))
    check(discardFile("assets/audience_network/"))
    check(discardFile("com/"))
    check(discardFile("com/example/dir/file"))
    check(discardFile("google/"))
    check(discardFile("google/protobuf/any.proto"))
    check(discardFile("billing.properties"))
    check(discardFile("stamp-cert-sha256"))
    check(discardFile("DebugProbesKt.bin"))
    check(discardFile("androidsupportmultidexversion.txt"))
    for (name in listOf(
        "assets/ad-viewer-old/index.js", "assets/audience_network2/test", "assets/game/billing.properties",
        "src/google/protobuf/any.proto", "assets/com/example", "META-INF/com/example",
        "assets/google/test", "com.example/file", "google2/item", "com", "google",
        "custom.properties", "META-INF/services/example", "resources.arsc", "res/xml/billing.properties",
    )) check(!discardFile(name))

    check(discardFile("META-INF/com/applovin/mediation/test-adapter/verification.properties"))
    check(discardFile("META-INF/native-image/io.sentry/sentry/native-image.properties"))
    check(!discardFile("META-INF/com/applovin/mediation/test-adapter/LICENSE"))
    check(!discardFile("okhttp3/internal/publicsuffix/publicsuffixes.gz"))
    check(discard("queries", "intent", "com.digitalturbine.ignite.cl.IgniteRemoteService"))
    check(discard("queries", "intent", "android.intent.action.VIEW", "sms"))
    check(!discard("queries", "intent", "android.intent.action.VIEW", "https"))
    check(!discard("intent-filter", "intent", "android.intent.action.VIEW", "sms"))
    check(discard("provider", "meta-data", "androidx.profileinstaller.ProfileInstallerInitializer"))
    check(discard("application", "receiver", "androidx.profileinstaller.ProfileInstallReceiver"))
    check(discard("manifest", "uses-permission", "android.permission.WAKE_LOCK"))
    check(!discard("manifest", "uses-permission", "android.permission.ACCESS_NETWORK_STATE"))
    check(discard("manifest", "uses-permission", "com.android.vending.BILLING"))
    check(discard("provider", "meta-data", "androidx.work.WorkManagerInitializer"))
    check(discard("application", "activity", "com.chartboost.sdk.Sample"))
    check(!discard("application", "activity", "com.miniclip.plagueinc.MainActivity"))
    check(!discard("provider", "meta-data", "androidx.lifecycle.ProcessLifecycleInitializer"))
    check(!discard("application", "activity", "com.ndemiccreations.supportnexus.HelpDeskActivity"))
    check(!discard("application", "activity", "com.example.UnknownActivity"))
    println("Morphe target, manifest and native rules passed")
}
