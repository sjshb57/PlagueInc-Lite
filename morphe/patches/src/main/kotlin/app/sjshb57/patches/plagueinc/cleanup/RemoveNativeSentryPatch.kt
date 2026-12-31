package app.sjshb57.patches.plagueinc.cleanup

import app.morphe.patcher.patch.packageMetadata
import app.morphe.patcher.patch.patch

@Suppress("unused")
val removeNativeSentryPatch = patch(
    name = "Remove Native Sentry",
    description = "Removes native crash reporting from the arm64 game library. Use with the Lite DEX.",
    default = true,
) {
    compatibleWith(plagueInc())
    category("Cleanup")
    execute {
        with(packageMetadata) { checkTarget(packageName, versionName, versionCode.toLong()) }
        cleanNative(sentryLibraries)
    }
}
