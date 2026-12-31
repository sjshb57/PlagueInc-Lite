import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from inputs import sha256
from preview import GAME, MANIFEST, SENTRY, assemble, check_input


class PreviewTest(unittest.TestCase):
    def test_reject_stale_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk, dex = Path(tmp) / "input", Path(tmp) / "payload"
            apk.write_bytes(b"game")
            dex.write_bytes(b"dex")
            report = {"source_sha256": sha256(apk), "output_sha256": sha256(dex)}
            for path in (apk, dex):
                before = path.read_bytes()
                path.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "Rerun strip_game"):
                    check_input(apk, dex, report)
                path.write_bytes(before)

    def test_rebuild_unsigned(self):
        source, payload, output = io.BytesIO(), io.BytesIO(), io.BytesIO()
        kept = {
            "assets/classes.dex": b"nested",
            "res/图.png": b"res",
            "resources.arsc": b"table",
            "META-INF/services/example": b"provider",
            "lib/arm64-v8a/libother.so": b"other",
        }
        removed = [
            "classes3.dex",
            "META-INF/MANIFEST.MF",
            "META-INF/OLD.SF",
            "META-INF/OLD.RSA",
            SENTRY,
        ]
        changes = {MANIFEST: b"manifest", GAME: b"patched"}
        with zipfile.ZipFile(source, "w") as z:
            for name in [*removed, *changes, "classes.dex"]:
                z.writestr(name, b"old")
            for name, data in kept.items():
                z.writestr(name, data)
        with zipfile.ZipFile(payload, "w") as z:
            z.writestr("classes.dex", b"new")
        with zipfile.ZipFile(source) as src, zipfile.ZipFile(payload) as dex:
            assemble(src, dex, changes, output)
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

    def test_dex_archive_cannot_replace_other_files(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("assets/data", b"unrelated")
        with zipfile.ZipFile(buf) as z:
            with self.assertRaisesRegex(ValueError, "Unexpected file"):
                assemble(z, z, {}, io.BytesIO())
