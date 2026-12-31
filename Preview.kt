import app.sjshb57.patches.plagueinc.cleanup.GAME_LIB
import app.sjshb57.patches.plagueinc.cleanup.NativeSentry
import com.reandroid.arsc.chunk.xml.AndroidManifestBlock
import com.reandroid.arsc.chunk.xml.ResXmlElement
import com.reandroid.arsc.value.ValueType
import java.io.File
import java.util.zip.ZipFile

private val ResXmlElement.androidName get() = AndroidManifestBlock.getAndroidNameValue(this).orEmpty()

private fun ResXmlElement.named(tag: String, value: String) =
    getElements(tag).asSequence().firstOrNull { it.androidName == value }
        ?: newElement(tag).apply { getOrCreateAndroidAttribute("name", 0x01010003).setValueAsString(value) }

private fun AndroidManifestBlock.update(billing: String, playTheme: Int) {
    require(packageName == "com.miniclip.plagueinc")
    val app = requireNotNull(applicationElement)
    app.removeElementsIf {
        it.name in setOf("service", "receiver", "activity") &&
            (it.androidName.startsWith("androidx.work.") ||
                it.androidName.startsWith("com.chartboost.sdk.") ||
                it.androidName == "androidx.room.MultiInstanceInvalidationService")
    }
    app.getElements("provider").asSequence().filter {
        it.androidName == "androidx.startup.InitializationProvider"
    }.forEach { provider ->
        provider.removeElementsIf { it.name == "meta-data" && it.androidName == "androidx.work.WorkManagerInitializer" }
    }

    // Restore the non-exported activities and store binding used by the retained AARs.
    addUsesPermission("com.android.vending.BILLING")
    val queries = manifestElement.getOrCreateElement("queries")
    queries.named("package", "com.android.vending")
    queries.named("package", "com.google.android.gms")
    val bind = "com.android.vending.billing.InAppBillingService.BIND"
    if (queries.getElements("intent").asSequence().none { it.getElement("action")?.androidName == bind }) {
        queries.newElement("intent").named("action", bind)
    }
    app.named("meta-data", "com.google.android.play.billingclient.version")
        .getOrCreateAndroidAttribute("value", 0x01010024).setValueAsString(billing)

    fun activity(name: String, theme: Int = 0x01030010) = app.named("activity", name).apply {
        getOrCreateAndroidAttribute("exported", 0x01010010).setValueAsBoolean(false)
        getOrCreateAndroidAttribute("theme", 0x01010000).setTypeAndData(ValueType.REFERENCE, theme)
    }
    for (name in listOf("ProxyBillingActivity", "ProxyBillingActivityV2")) {
        activity("com.android.billingclient.api.$name")
            .getOrCreateAndroidAttribute("configChanges", 0x0101001f).setTypeAndData(ValueType.HEX, 0x5b0)
    }
    activity("com.google.android.gms.common.api.GoogleApiActivity")
    activity("com.google.android.play.core.common.PlayCoreDialogWrapperActivity", playTheme)
        .getOrCreateAndroidAttribute("stateNotNeeded", 0x01010016).setValueAsBoolean(true)
    refreshFull()
}

fun main(args: Array<String>) {
    val (source, dir, billing, theme) = args
    ZipFile(source).use { apk ->
        fun read(path: String) = apk.getInputStream(requireNotNull(apk.getEntry(path)) { "Missing $path" })
        val manifest = read("AndroidManifest.xml").use { AndroidManifestBlock.load(it) }
        manifest.update(billing, theme.toInt())
        manifest.writeBytes(File(dir, "AndroidManifest.xml"))
        val original = read(GAME_LIB).use { it.readBytes() }
        File(dir, GAME_LIB.substringAfterLast('/')).writeBytes(NativeSentry(original).strip())
    }
}
