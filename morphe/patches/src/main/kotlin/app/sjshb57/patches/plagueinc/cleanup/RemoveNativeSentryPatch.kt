package app.sjshb57.patches.plagueinc.cleanup

import app.morphe.patcher.patch.AppTarget
import app.morphe.patcher.patch.Compatibility
import app.morphe.patcher.patch.classDefByOrNull
import app.morphe.patcher.patch.deleteResource
import app.morphe.patcher.patch.listApkEntries
import app.morphe.patcher.patch.patch
import app.morphe.patcher.patch.resourceFile

@Suppress("unused")
val removeNativeSentryPatch = patch(
    name = "Remove Native Sentry",
    description = "Removes native crash reporting from the arm64 game library. Use with the Lite DEX.",
    default = true,
) {
    compatibleWith(
        Compatibility("com.miniclip.plagueinc", "Plague Inc.", targets = listOf(AppTarget("1.28.2")))
    )
    category("Cleanup")

    execute {
        require(
            classDefByOrNull("Lio/sentry/Sentry;") == null &&
                classDefByOrNull("Lcom/miniclip/plagueinc/CrashReporting;") == null
        ) { "Apply the Lite DEX first" }
        val libraries = listApkEntries("lib/").filter { it.endsWith("/libPlagueIncAndroidNative.so") }
        require(libraries == listOf(GAME_LIB)) { "Requires the arm64 game library in a single APK" }
        val file = resourceFile(GAME_LIB)
        file.writeBytes(NativeSentry(file.readBytes()).strip())
        deleteResource(SENTRY_LIB)
    }
}
