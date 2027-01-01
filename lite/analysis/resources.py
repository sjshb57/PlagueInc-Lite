"""Read resource IDs and manifest entry points without rebuilding resources."""

import struct
import xml.etree.ElementTree as ET
import zipfile

from lite.inputs import COMPILE_API, sdk_file


def chunks(data):
    if len(data) < 8:
        raise ValueError("Truncated resource container")
    _, header, total = struct.unpack_from("<HHI", data)
    if not 8 <= header <= total <= len(data):
        raise ValueError("Bad resource container")
    p = header
    while p < total:
        if total - p < 8:
            raise ValueError("Truncated resource chunk")
        tag, size, length = struct.unpack_from("<HHI", data, p)
        if not 8 <= size <= length <= total - p:
            raise ValueError("Bad resource chunk")
        yield tag, size, memoryview(data)[p : p + length]
        p += length


def pool(data):
    header, _, count, _, flags, start = struct.unpack_from("<HIIIII", data, 2)
    strings = []
    for i in range(count):
        p = start + struct.unpack_from("<I", data, header + 4 * i)[0]
        if flags & 256:
            p += 2 if data[p] & 128 else 1
            size = data[p]
            p += 1
            if size & 128:
                size = (size & 127) << 8 | data[p]
                p += 1
            text = bytes(data[p : p + size]).decode("utf8", "replace")
        else:
            size = struct.unpack_from("<H", data, p)[0]
            p += 2
            if size & 0x8000:
                size = (size & 0x7FFF) << 16 | struct.unpack_from("<H", data, p)[0]
                p += 2
            text = bytes(data[p : p + size * 2]).decode("utf-16le", "replace")
        strings.append(text)
    return strings


def resource_names(data):
    names = {}
    for tag, header, package in chunks(data):
        if tag != 0x200:
            continue
        package_id = struct.unpack_from("<I", package, 8)[0]
        types_at, _, keys_at = struct.unpack_from("<III", package, 268)
        types = pool(package[types_at:])
        keys = pool(package[keys_at:])
        shift = struct.unpack_from("<I", package, 284)[0] if header >= 288 else 0
        for kind, size, table in chunks(package):
            if kind != 0x201:
                continue
            t, flags, _, count, start = struct.unpack_from("<BBHII", table, 8)
            for i in range(count):
                index = i
                if flags & 1:
                    index, offset = struct.unpack_from("<HH", table, size + 4 * i)
                    offset *= 4
                elif flags & 2:
                    offset = struct.unpack_from("<H", table, size + 2 * i)[0]
                    if offset == 0xFFFF:
                        continue
                    offset *= 4
                else:
                    offset = struct.unpack_from("<I", table, size + 4 * i)[0]
                    if offset == 0xFFFFFFFF:
                        continue
                small, entry_flags, full = struct.unpack_from(
                    "<HHI", table, start + offset
                )
                key = keys[small if entry_flags & 8 else full]
                rid = package_id << 24 | (t + shift) << 16 | index
                names[rid] = types[t - 1] + "/" + key.replace(".", "_")
    return names


def xml_elements(data):
    strings = []
    for tag, size, node in chunks(data):
        if tag == 1:
            strings = pool(node)
        if tag != 0x102:
            continue
        name, start, stride, count = struct.unpack_from("<IHHH", node, size + 4)
        element = strings[name]
        attrs = {}
        for i in range(count):
            off = size + start + i * stride
            kind = node[off + 15]
            if kind not in (3, 0x10, 0x11):
                continue
            key = strings[struct.unpack_from("<I", node, off + 4)[0]]
            value = struct.unpack_from("<I", node, off + 16)[0]
            if kind == 3:
                attrs[key] = strings[value]
            elif element == "manifest" and key in ("versionCode", "versionCodeMajor"):
                attrs[key] = value
        yield element, attrs


def xml_entries(data, manifest=False):
    result = set()
    package = ""
    for element, attrs in xml_elements(data):
        if not manifest:
            view = attrs.get("class", "") if element == "view" else element
            if "." in view and not view.startswith("android."):
                result.add("L" + view.replace(".", "/") + ";")
            continue
        if element == "manifest":
            package = attrs["package"]
        if element in (
            "application",
            "activity",
            "service",
            "receiver",
            "provider",
            "instrumentation",
        ):
            keys = ("name", "appComponentFactory", "backupAgent")
        elif element == "activity-alias":
            keys = ("targetActivity",)
        elif element == "meta-data" and attrs.get("value") == "androidx.startup":
            keys = ("name",)
        else:
            continue
        for key in keys:
            if key in attrs:
                name = attrs[key]
                if name.startswith("."):
                    name = package + name
                elif "." not in name:
                    name = package + "." + name
                result.add("L" + name.replace(".", "/") + ";")
    return result


def linked_name(src, names, owner, field):
    value = src.static_ints.get((owner, field))
    if not owner.endswith("/R$styleable;"):
        return owner.split("$")[-1][:-1] + "/" + field, names.get(value)
    prefix = field
    while "_" in prefix:
        prefix = prefix.rsplit("_", 1)[0]
        if (prefix, "[I") not in src.classes[owner].fields:
            continue
        attr = field[len(prefix) + 1 :]
        expected = (
            "android:attr/" + attr[8:]
            if attr.startswith("android_")
            else "attr/" + attr
        )
        values = src.arrays.get((owner, prefix), ())
        actual = (
            names.get(values[value])
            if value is not None and 0 <= value < len(values)
            else None
        )
        return expected, actual
    return field, None


def audit(apk, src, report):
    with zipfile.ZipFile(apk) as z:
        names = resource_names(z.read("resources.arsc"))
    public = ET.fromstring(sdk_file(COMPILE_API, "data/res/values/public-final.xml"))
    for item in public.findall("./public[@type='attr']"):
        names[int(item.attrib["id"], 0)] = "android:attr/" + item.attrib["name"]
    mismatches = []
    counts = {"ids": 0, "indices": 0, "arrays": 0}
    for _, owner, field, sig in report["resource_fields"]:
        if sig == "[I":
            if (owner, field) not in src.arrays:
                mismatches.append([owner, field, "array", None])
            else:
                counts["arrays"] += 1
            continue
        expected, actual = linked_name(src, names, owner, field)
        if not actual or expected != actual:
            mismatches.append([owner, field, expected, actual])
        else:
            counts["indices" if owner.endswith("/R$styleable;") else "ids"] += 1
    report["resource_mismatches"] = mismatches
    return counts | {"mismatches": len(mismatches)}


def entry_points(apk):
    views, services = set(), set()
    with zipfile.ZipFile(apk) as z:
        manifest = xml_entries(z.read("AndroidManifest.xml"), True)
        for name in z.namelist():
            if name.startswith("res/") and name.endswith(".xml"):
                data = z.read(name)
                if data.startswith(b"\x03\x00"):
                    views.update(xml_entries(data))
            elif name.startswith("META-INF/services/"):
                for line in z.read(name).decode("utf8").splitlines():
                    provider = line.split("#", 1)[0].strip()
                    if provider:
                        services.add("L" + provider.replace(".", "/") + ";")
    return manifest, views, services
