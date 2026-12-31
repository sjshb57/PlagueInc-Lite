package app.sjshb57.patches.plagueinc.cleanup

import app.morphe.patcher.patch.classDefByOrNull
import app.morphe.patcher.patch.deleteResource
import app.morphe.patcher.patch.listApkEntries
import app.morphe.patcher.patch.packageMetadata
import app.morphe.patcher.patch.patch
import app.morphe.patcher.patch.removeClasses
import app.morphe.patcher.patch.resourceXml
import app.morphe.patcher.xml.XmlElement
import java.util.function.Supplier

private const val MAIN = "Lcom/miniclip/plagueinc/MainActivity;"

private const val ROOT = "extensions/plagueinc/"
private val loader = object {}.javaClass.classLoader!!
private fun payload(name: String) = requireNotNull(loader.getResourceAsStream(ROOT + name))

// The bundle contains the entire game DEX for a single version.
private val liteTargets = payload("version").bufferedReader().use { reader ->
    val version = reader.readText().trim()
    listOf(gameTargets.single { it.version == version })
}

private val clearGame = patch {
    execute {
        with(packageMetadata) { checkTarget(packageName, versionName, versionCode.toLong(), liteTargets) }
        require(classDefByOrNull(MAIN) != null) { "Missing game DEX" }
        removeClasses { true }
    }
}

private fun XmlElement.clean() {
    for (child in children.toList()) {
        val target = if (child.tag == "intent") child.children("action").firstOrNull() else child
        val scheme = if (child.tag == "intent") child.children("data").singleOrNull()?.attribute("android:scheme") else null
        if (discard(tag, child.tag, target?.attribute("android:name").orEmpty(), scheme)) {
            child.remove()
        } else if (child.tag in manifestContainers) {
            child.clean()
        }
    }
}

@Suppress("unused")
val litePatch = patch(
    name = "Plague Inc. Lite",
    description = "Installs the Lite DEX, cleans the manifest and removes native SDKs, ad assets and SDK metadata.",
    default = true,
) {
    compatibleWith(plagueInc(liteTargets))
    category("Cleanup")
    dependsOn(clearGame)
    extendWithAll {
        val names = payload("dex.list").bufferedReader().use { it.readLines() }
        names.map { name -> Supplier { payload(name) } }
    }
    execute {
        require(
            classDefByOrNull(MAIN) != null &&
                classDefByOrNull("Landroidx/core/app/CoreComponentFactory;") != null
        ) { "Incomplete Lite DEX" }
        resourceXml("AndroidManifest.xml").use { xml ->
            xml.root.clean()
            xml.root.children("application").single().removeAttribute("android:extractNativeLibs")
        }
        cleanNative(sdkLibraries)
        listApkEntries().filter(::discardFile).forEach { deleteResource(it) }
    }
}
