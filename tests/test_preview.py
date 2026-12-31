import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from lite import __version__
from lite.inputs import sha256
from lite.morphe import write_payload
from lite.preview import GAME_LIB, MANIFEST, assemble, check_input


class PreviewTest(unittest.TestCase):
    def test_reject_stale_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, dex = Path(tmp) / "input", Path(tmp) / "payload"
            apk.write_bytes(b"game")
            dex.write_bytes(b"dex")
            report = {"source_sha256": sha256(apk), "output_sha256": sha256(dex)}
            with self.assertRaisesRegex(ValueError, "Lite version"):
                check_input(apk, dex, report)
            report["lite_version"] = __version__
            for path in (apk, dex):
                before = path.read_bytes()
                path.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "Rerun python -m lite strip"):
                    check_input(apk, dex, report)
                path.write_bytes(before)

    def test_packaged_resources_cannot_be_replaced_or_deleted(self):
        with zipfile.ZipFile(io.BytesIO(), "w") as z:
            z.writestr("classes.dex", b"new")
            for name in ("res/layout/main.xml", "resources.arsc"):
                for changes, removed in (({name: b"changed"}, ()), ({}, [name])):
                    with self.assertRaisesRegex(ValueError, "packaged resources"):
                        assemble(z, z, changes, io.BytesIO(), removed)

    def test_rebuild_unsigned(self):
        source, payload, output = io.BytesIO(), io.BytesIO(), io.BytesIO()
        kept = {
            "assets/classes.dex": b"nested",
            "assets/libnms.so": b"untouched",
            "assets/billing.properties": b"keep",
            "assets/ad-viewer-extra/data.js": b"keep",
            "res/layout/main.xml": b"binary XML",
            "lib/arm64-v8a/libc++_shared.so": b"runtime",
            "res/图.png": b"res",
            "resources.arsc": b"table",
            "META-INF/services/example": b"provider",
            "lib/arm64-v8a/libother.so": b"other",
        }
        cleanup = {
            "lib/arm64-v8a/libsentry.so",
            "lib/arm64-v8a/libnms.so",
            "assets/ad-viewer/ad.html",
            "assets/audience_network/js/data.js",
            "billing.properties",
        }
        removed = [
            "classes3.dex",
            "META-INF/MANIFEST.MF",
            "META-INF/OLD.SF",
            "META-INF/OLD.RSA",
            *cleanup,
        ]
        changes = {MANIFEST: b"manifest", GAME_LIB: b"patched"}
        with zipfile.ZipFile(source, "w") as z:
            for name in [*removed, *changes, "classes.dex"]:
                z.writestr(name, b"old")
            for name, data in kept.items():
                z.writestr(name, data)
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr("classes.dex", b"new")
        with zipfile.ZipFile(source) as src, zipfile.ZipFile(payload) as dex:
            assemble(src, dex, changes, output, cleanup)
        with zipfile.ZipFile(output) as z:
            self.assertEqual(
                {n: z.read(n) for n in z.namelist()},
                kept | changes | {"classes.dex": b"new"},
            )
            for entry in z.infolist():
                pos = entry.header_offset
                lengths = struct.unpack_from("<HH", output.getvalue(), pos + 26)
                align = 16384 if entry.filename.endswith(".so") else 4
                self.assertEqual((pos + 30 + sum(lengths)) % align, 0)

    def test_payload_contains_only_root_dex_in_order(self):
        src, result = io.BytesIO(), io.BytesIO()
        names = ["classes.dex", "classes2.dex", "classes3.dex"]
        with zipfile.ZipFile(src, "w") as z:
            for name in names:
                z.writestr(name, name.encode())
        with zipfile.ZipFile(result, "w") as z:
            z.writestr("classes.dex", b"patch")
            write_payload(z, src)
        root = "extensions/plagueinc/"
        with zipfile.ZipFile(result) as z:
            self.assertEqual(z.read("classes.dex"), b"patch")
            self.assertEqual(z.read(root + "dex.list").decode().splitlines(), names)
            for name in names:
                self.assertEqual(z.read(root + name), name.encode())

    def test_payload_rejects_unexpected_files_and_missing_dex(self):
        for name in ("classes2.dex", "assets/classes.dex", "AndroidManifest.xml"):
            with self.subTest(name=name):
                src = io.BytesIO()
                with zipfile.ZipFile(src, "w") as z:
                    z.writestr(name, b"other")
                with (
                    zipfile.ZipFile(io.BytesIO(), "w") as out,
                    self.assertRaises(ValueError),
                ):
                    write_payload(out, src)

    def test_dex_archive_cannot_replace_other_files(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("assets/data", b"unrelated")
        with (
            zipfile.ZipFile(buf) as z,
            self.assertRaisesRegex(ValueError, "Unexpected file"),
        ):
            assemble(z, z, {}, io.BytesIO())
