package app.sjshb57.patches.plagueinc.cleanup

import app.morphe.patcher.patch.ApkFileType
import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.SupportedAbi
import app.morphe.patcher.patch.classDefByOrNull
import app.morphe.patcher.patch.deleteResource
import app.morphe.patcher.patch.listApkEntries
import app.morphe.patcher.patch.resourceFile

internal const val MAIN = "Lcom/miniclip/plagueinc/MainActivity;"
private val target = AppTarget("1.28.3", mapOf(SupportedAbi.ARM64_V8A to 185279581), minSdk = 32)
internal val plagueInc = Compatibility(
    "com.miniclip.plagueinc", "Plague Inc.", apkFileType = ApkFileType.APK, targets = listOf(target),
)

internal fun checkTarget(packageName: String, version: String, code: Long) {
    require(packageName == plagueInc.packageName && version == target.version && target.supports(version, code)) {
        "Expected Plague Inc. ${target.version} for arm64"
    }
}

internal fun cleanNative(libraries: Set<String>) {
    require(
        classDefByOrNull(MAIN) != null &&
            classDefByOrNull("Lio/sentry/Sentry;") == null &&
            classDefByOrNull("Lcom/miniclip/plagueinc/CrashReporting;") == null
    ) { "Apply the Lite DEX first" }
    val entries = listApkEntries("lib/")
    checkLibraries(entries)
    val file = resourceFile(GAME_LIB)
    file.writeBytes(NativeSentry(file.readBytes()).strip())
    entries.filter { it in libraries }.forEach { deleteResource(it) }
}
