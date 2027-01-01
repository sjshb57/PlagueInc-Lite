import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from lite import __version__
from lite.inputs import sha256
from lite.preview import GAME_LIB, MANIFEST, assemble, check_input, check_target


class PreviewTest(unittest.TestCase):
    def test_target_package_version_and_architecture(self):
        apk = io.BytesIO()
        runtime = "lib/arm64-v8a/libc++_shared.so"
        attrs = {
            "package": "com.miniclip.plagueinc",
            "versionName": "1.28.3",
            "versionCode": 185279581,
        }
        with zipfile.ZipFile(apk, "w") as src:
            for name in (MANIFEST, GAME_LIB, "resources.arsc"):
                src.writestr(name, b"sample")
        with self.assertRaisesRegex(ValueError, "libc"):
            check_target(apk)
        with patch(
            "lite.preview.xml_elements", return_value=iter([("manifest", attrs)])
        ):
            check_target(apk, require_native=False)
        with zipfile.ZipFile(apk, "a") as src:
            src.writestr(runtime, b"runtime")
        with patch(
            "lite.preview.xml_elements", return_value=iter([("manifest", attrs)])
        ):
            check_target(apk)
        for key, value in (
            ("package", "example"),
            ("versionName", "1.28.4"),
            ("versionCode", 1),
            ("versionCodeMajor", 1),
        ):
            with (
                self.subTest(key=key),
                patch(
                    "lite.preview.xml_elements",
                    return_value=iter([("manifest", attrs | {key: value})]),
                ),
                self.assertRaisesRegex(ValueError, "Expected"),
            ):
                check_target(apk)
        with zipfile.ZipFile(apk, "a") as src:
            src.writestr("lib/x86/libPlagueIncAndroidNative.so", b"wrong")
        with self.assertRaisesRegex(ValueError, "arm64"):
            check_target(apk)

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
                if name in ("resources.arsc", "res/layout/main.xml"):
                    z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
                else:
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
            self.assertEqual(
                z.getinfo("resources.arsc").compress_type, zipfile.ZIP_STORED
            )
            self.assertEqual(
                z.getinfo("res/layout/main.xml").compress_type, zipfile.ZIP_DEFLATED
            )
            for entry in z.infolist():
                if entry.compress_type != zipfile.ZIP_STORED:
                    continue
                pos = entry.header_offset
                lengths = struct.unpack_from("<HH", output.getvalue(), pos + 26)
                align = 16384 if entry.filename.endswith(".so") else 4
                self.assertEqual((pos + 30 + sum(lengths)) % align, 0)

    def test_dex_archive_cannot_replace_other_files(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("assets/data", b"unrelated")
        with (
            zipfile.ZipFile(buf) as z,
            self.assertRaisesRegex(ValueError, "Unexpected file"),
        ):
            assemble(z, z, {}, io.BytesIO())
