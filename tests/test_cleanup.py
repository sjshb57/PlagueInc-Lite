import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from lite.analysis.dex import Index
from lite.analysis.versions import dependency_versions
from lite.dependencies import write_jar
from lite.game.targets import GAME
from lite.strip import trim_constants, unused_constants


class CleanupTest(unittest.TestCase):
    def test_only_unused_game_constants_are_removed(self):
        src, lib = Index(), Index()
        owner = GAME + "R$color;"
        for name in ("fromGame", "fromLibrary", "unused"):
            src.static_ints[owner, name] = 1
        src.static_ints[GAME + "R$id;", "named"] = 2
        src.static_ints["Landroidx/core/R$color;", "other"] = 3
        src.used_fields.add((owner, "fromGame", "I", True))
        lib.used_fields.add((owner, "fromLibrary", "I", True))
        self.assertEqual(unused_constants(src, lib), {owner: {"unused"}})
        fields = ".field public static fromGame:I = 0x1\n.field public static unused:[I = null\n"
        output = trim_constants(
            fields + ".field public static final unused:I = 0x2", {"unused"}
        )
        self.assertEqual(output, fields)

    def test_versions_match_by_coordinate_and_ignore_unusable_markers(self):
        apk = io.BytesIO()
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr(
                "core-common.properties", "version = 2.0.4\nclient = core-common"
            )
            z.writestr("billing.properties", "version=1.0.0\nclient=other")
            z.writestr("META-INF/androidx.gridlayout_gridlayout.version", "0.1.0\n")
            z.writestr(
                "META-INF/androidx.lifecycle_lifecycle-runtime.version",
                "task ':writeVersionFile'",
            )
            z.writestr("META-INF/kotlinx_coroutines_core.version", "1.10.2")
            z.writestr("META-INF/CERT.RSA", "version=9.9.9")
        versions = dependency_versions(apk)
        grid = "androidx.gridlayout:gridlayout"
        self.assertEqual(
            versions["detected"],
            {
                "com.google.android.play:core-common": "2.0.4",
                "org.jetbrains.kotlinx:kotlinx-coroutines-core-jvm": "1.10.2",
                grid: "0.1.0",
            },
        )
        self.assertEqual(versions["differences"][grid]["apk"], "0.1.0")

    def test_cct_filter_is_limited_to_the_backend_factory(self):
        factory = "com/google/android/datatransport/cct/CctBackendFactory.class"
        entries = {
            factory,
            "example/CctBackendFactory.class",
            "com/google/android/datatransport/cct/CCTDestination.class",
        }
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            for name in entries:
                z.writestr(name, b"code")
        with tempfile.TemporaryDirectory() as d:
            for name, shrink, expected in [
                ("transport-backend-cct-1.jar", True, entries - {factory}),
                ("transport-backend-cct-1.jar", False, entries),
                ("other.jar", True, entries),
            ]:
                jar = Path(d) / name
                write_jar(jar, data.getvalue(), shrink)
                with zipfile.ZipFile(jar) as z:
                    self.assertEqual(set(z.namelist()), expected)
