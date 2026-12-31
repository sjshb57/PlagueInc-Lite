package app.sjshb57.patches.plagueinc.cleanup

import java.nio.ByteBuffer
import java.nio.ByteOrder

// ELF64 little-endian, Android arm64, ordinary RELA and 16-byte PLT entries.
internal class NativeSentry(input: ByteArray) {
    private val bytes = input.copyOf()
    private val elf = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
    private fun word(at: Int) = elf.getInt(at)
    private fun offset(at: Int) = elf.getLong(at).also { require(it in 0..Int.MAX_VALUE) }.toInt()
    private fun string(at: Int): String {
        require(at in bytes.indices) { "Invalid ELF string offset" }
        var end = at
        while (end < bytes.size && bytes[end].toInt() != 0) end++
        require(end < bytes.size) { "Unterminated ELF string" }
        return String(bytes, at, end - at, Charsets.UTF_8)
    }

    private class Section(val start: Int, val size: Int, val address: Int) {
        fun rows(width: Int): IntProgression {
            require(size % width == 0)
            return start until start + size step width
        }
    }

    private val sections: Map<String, Section>

    init {
        require(
            bytes.size >= 64 && word(0) == 0x464c457f && word(4) and 0xffff == 0x0102 &&
                word(16) == 0xb70003 && elf.getShort(58).toInt() == 64
        ) { "Expected an arm64 ELF shared library" }
        val table = offset(40)
        val count = elf.getShort(60).toInt() and 0xffff
        val nameIndex = elf.getShort(62).toInt() and 0xffff
        require(nameIndex in 1 until count && table <= bytes.size - 64 * count) { "Invalid ELF section table" }
        val names = offset(table + 64 * nameIndex + 24)
        sections = (0 until count).associate {
            val at = table + 64 * it
            string(names + word(at)) to Section(offset(at + 24), offset(at + 32), offset(at + 16))
        }
        require(sections.keys.none { it.startsWith(".android.rel") || it == ".hash" })
    }

    private fun section(name: String): Section {
        val section = requireNotNull(sections[name]) { "Missing ELF section: $name" }
        require(section.size <= bytes.size - section.start) { "Truncated ELF section: $name" }
        return section
    }
    private val strings = section(".dynstr").start
    private val symbols = section(".dynsym")
    private fun symbol(index: Int) = symbols.start + 24 * index
    private fun name(row: Int) = string(strings + word(row))

    fun strip(): ByteArray {
        val entries = section(".dynamic").rows(16)
        val dynamic = entries.takeWhile { offset(it) != 0 }
        require(dynamic.isNotEmpty() && dynamic.last() < entries.last) { "Unterminated dynamic table" }
        val needed = requireNotNull(dynamic.singleOrNull {
            offset(it) == 1 && string(strings + offset(it + 8)) == "libsentry.so"
        }) { "Expected an original game library with a libsentry.so dependency" }
        val imports = symbols.rows(24).filter { name(it).startsWith("sentry_") }
        require(imports.isNotEmpty())
        val indices = imports.map { (it - symbols.start) / 24 }.toSet()
        val firstHashed = word(section(".gnu.hash").start + 4)
        require(imports.all { elf.getShort(it + 6).toInt() == 0 } && indices.all { it in 1 until firstHashed })
        require(section(".rela.dyn").rows(24).none { word(it + 12) in indices })

        val plt = section(".plt")
        val slots = mutableMapOf<Int, String>()
        val removed = mutableListOf<Int>()
        for ((i, row) in section(".rela.plt").rows(24).withIndex()) {
            val index = word(row + 12)
            val pc = plt.address + 32 + i * 16
            slots[pc] = name(symbol(index))
            if (index !in indices) continue
            val at = plt.start + pc - plt.address
            val adrp = word(at)
            val ldr = word(at + 4)
            val pages = ((adrp shl 8 shr 13) shl 2) or (adrp ushr 29 and 3)
            val got = (pc and -4096) + (pages shl 12) + (ldr ushr 10 and 4095) * 8
            require(adrp and 0x9f00001f.toInt() == 0x90000010.toInt())
            require(ldr and 0xffc003ff.toInt() == 0xf9400211.toInt())
            require(word(row + 8) == 1026 && got == offset(row)) { "Unexpected Sentry PLT entry" }
            removed += row
        }
        require(removed.map { word(it + 12) }.toSet() == indices)
        skipEvents(slots)

        // Keep indices, GNU hash chains, PLT slots and all segment boundaries intact.
        for (row in removed) elf.putLong(row + 8, 0) // R_AARCH64_NONE
        val erase = (imports.map { word(it) } + offset(needed + 8)).map {
            it until it + string(strings + it).length
        }
        require(symbols.rows(24).none { row -> row !in imports && erase.any { word(row) in it } })
        for (index in indices) {
            val row = symbol(index)
            bytes.fill(0, row, row + 24)
            elf.putInt(row + 4, 0xfff10210.toInt()) // unnamed hidden absolute symbol, no lookup
            elf.putShort(section(".gnu.version").start + 2 * index, 0)
        }
        for (range in erase) {
            require(bytes[strings + range.first - 1].toInt() == 0)
            bytes.fill(0, strings + range.first, strings + range.last + 1)
        }
        bytes.copyInto(bytes, needed, needed + 16, dynamic.last() + 32)
        return bytes
    }

    private fun skipEvents(slots: Map<Int, String>) {
        val text = section(".text")
        fun target(pc: Int): Int? {
            val op = word(text.start + pc - text.address)
            return if (op and 0x7c000000 == 0x14000000) pc + (op shl 6 shr 4) else null
        }
        fun nextCall(from: Int, end: Int) = (from until end step 4)
            .firstOrNull { target(it) != null }?.let { slots[target(it)] }
        val sentry = slots.filterValues { it.startsWith("sentry_") }
        val pending = mutableMapOf<Int, String>()
        for (pc in text.address until text.address + text.size step 4) {
            val dest = target(pc) ?: continue
            val call = sentry[dest] ?: continue
            require(word(text.start + pc - text.address) < 0) { "Unexpected tail call" }
            pending[pc] = call
        }
        require(pending.values.toSet() == sentry.values.toSet())
        for (row in symbols.rows(24)) {
            val fn = name(row)
            val report = fn.startsWith("_Z11ReportError")
            if (!report && !fn.startsWith("_Z6LogErr") && !fn.startsWith("_Z7LogInfo")) continue
            val start = offset(row + 8)
            val end = start + offset(row + 16)
            val calls = pending.filterKeys { it in start until end }.toSortedMap()
            if (calls.isEmpty()) continue
            val first = calls.firstKey()
            val last = calls.lastKey()
            val open = if (report) "sentry_value_new_message_event" else "sentry_value_new_breadcrumb"
            val close = if (report) "sentry_capture_event" else "sentry_add_breadcrumb"
            require(calls[first] == open && calls[last] == close && last + 4 < end)
            val cleanup = if (report) "_ZdlPvm" else "_ZN5Mutex6UnlockEv"
            require(nextCall(last + 4, end) == cleanup) { "Missing cleanup after event: $fn" }
            for (pc in first..last step 4) {
                val dest = target(pc) ?: continue
                require(pc in calls || (report && slots[dest] == "gettid")) { "Mixed event block: $fn" }
            }
            // Resume immediately after submission, before string destruction or Mutex::Unlock.
            for (pc in calls.keys) {
                elf.putInt(text.start + pc - text.address, 0x14000000 or ((last + 4 - pc) / 4))
                pending.remove(pc)
            }
        }
        require(pending.isEmpty()) { "Unhandled Sentry calls: $pending" }
    }
}
