package app.sjshb57.patches.plagueinc.cleanup

import app.morphe.patcher.patch.ApkFileType
import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.SupportedAbi
import app.morphe.patcher.patch.classDefByOrNull
import app.morphe.patcher.patch.deleteResource
import app.morphe.patcher.patch.listApkEntries
import app.morphe.patcher.patch.resourceFile

private const val PACKAGE = "com.miniclip.plagueinc"
internal val gameTargets = listOf(
    AppTarget("1.28.2", mapOf(SupportedAbi.ARM64_V8A to 183115437), minSdk = 32),
    AppTarget("1.28.3", mapOf(SupportedAbi.ARM64_V8A to 185279581), minSdk = 32),
)

internal fun plagueInc(targets: List<AppTarget> = gameTargets) =
    Compatibility(PACKAGE, "Plague Inc.", apkFileType = ApkFileType.APK, targets = targets)

internal fun checkTarget(packageName: String, version: String, code: Long, targets: List<AppTarget> = gameTargets) {
    require(packageName == PACKAGE && targets.any { it.version == version && it.supports(version, code) }) {
        "Expected Plague Inc. for arm64: ${targets.map { it.version }.joinToString()}"
    }
}

internal fun cleanNative(libraries: Set<String>) {
    require(
        classDefByOrNull("Lio/sentry/Sentry;") == null &&
            classDefByOrNull("Lcom/miniclip/plagueinc/CrashReporting;") == null
    ) { "Apply the Lite DEX first" }
    val entries = listApkEntries("lib/")
    checkLibraries(entries)
    val file = resourceFile(GAME_LIB)
    file.writeBytes(NativeSentry(file.readBytes()).strip())
    entries.filter { it in libraries }.forEach { deleteResource(it) }
}
