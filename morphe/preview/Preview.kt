import app.sjshb57.patches.plagueinc.cleanup.GAME_LIB
import app.sjshb57.patches.plagueinc.cleanup.NativeSentry
import app.sjshb57.patches.plagueinc.cleanup.checkLibraries
import app.sjshb57.patches.plagueinc.cleanup.checkTarget
import app.sjshb57.patches.plagueinc.cleanup.discard
import app.sjshb57.patches.plagueinc.cleanup.manifestContainers
import app.sjshb57.patches.plagueinc.cleanup.sdkLibraries
import com.reandroid.arsc.chunk.xml.AndroidManifestBlock
import com.reandroid.arsc.chunk.xml.ResXmlElement
import java.io.File
import java.util.zip.ZipFile

private fun ResXmlElement.clean() {
    removeElementsIf { child ->
        val target = if (child.name == "intent") child.getElement("action") else child
        val value = target?.let { AndroidManifestBlock.getAndroidNameValue(it) }.orEmpty()
        discard(name, child.name, value)
    }
    elements.asSequence().filter { it.name in manifestContainers }
        .forEach { it.clean() }
}

fun main(args: Array<String>) {
    val (source, dir) = args
    ZipFile(source).use { apk ->
        fun read(path: String) = apk.getInputStream(requireNotNull(apk.getEntry(path)) { "Missing $path" })
        val libraries = apk.entries().asSequence().map { it.name }.filter { it.startsWith("lib/") }.toList()
        checkLibraries(libraries)
        val manifest = read("AndroidManifest.xml").use { AndroidManifestBlock.load(it) }
        checkTarget(manifest.packageName, manifest.versionName, manifest.versionCode.toLong())
        manifest.manifestElement.clean()
        manifest.applicationElement.removeAttributesWithId(0x010104ea) // android:extractNativeLibs
        manifest.refreshFull()
        manifest.writeBytes(File(dir, "AndroidManifest.xml"))
        val original = read(GAME_LIB).use { it.readBytes() }
        File(dir, GAME_LIB.substringAfterLast('/')).writeBytes(NativeSentry(original).strip())
        File(dir, "removed.txt").writeText(libraries.filter { it in sdkLibraries }.joinToString("\n"))
    }
}
