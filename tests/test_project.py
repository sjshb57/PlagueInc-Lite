import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from lite.analysis.abi import collect, member_status, resolve
from lite.analysis.dex import Class, Index
from lite.analysis.instructions import styleable_arrays
from lite.analysis.resources import chunks, linked_name
from lite.dependencies import keep_rules
from lite.game.checks import check_activity, check_inheritance, check_members
from lite.game.targets import GAME, MAIN, is_game
from lite.inputs import fetch, locked_modules


class AbiTest(unittest.TestCase):
    def setUp(self):
        self.base = Class(1, "", ())
        self.child = Class(1, "LBase;", ())
        self.classes = {"LBase;": self.base, "LChild;": self.child}
        self.base.methods["request", "(I)Z"] = 1
        self.base.methods["<init>", "()V"] = 1

    def test_linked_calls_include_platform_methods(self):
        host = Index()
        host.calls.add(("[I", "clone", "()Ljava/lang/Object;", 0))
        host.calls.add(("LChild;", "request", "(I)Z", 0))
        check_members(host, self.classes)
        host.calls.add(("Landroid/view/View;", "missing", "()V", 0))
        with self.assertRaisesRegex(ValueError, "Unresolved host member"):
            check_members(host, self.classes)

    def test_optimized_parent_stays_extensible(self):
        host = Index()
        host.classes["LChild;"] = self.child
        self.child.methods["request", "(I)Z"] = 1
        library = {"LBase;": self.base}
        check_inheritance(host, library, self.classes)
        self.base.methods["request", "(I)Z"] = 0x11
        with self.assertRaisesRegex(ValueError, "cannot override"):
            check_inheritance(host, library, self.classes)
        self.base.flags = 0x11
        with self.assertRaisesRegex(ValueError, "extends final"):
            check_inheritance(host, library, self.classes)

    def test_activity_entry_points_are_inferred_from_source(self):
        source, host = Index(), Index()
        source.classes[MAIN] = Class(
            1, "", (), {("newCallback", "(Z)V"): 1, ("privateMethod", "()V"): 2}
        )
        host.classes[MAIN] = Class(1, "", (), {("newCallback", "(Z)V"): 1})
        check_activity(source, host)
        host.classes[MAIN].methods.clear()
        with self.assertRaisesRegex(ValueError, "newCallback"):
            check_activity(source, host)

    def test_parent_lookup(self):
        self.assertEqual(
            resolve(self.classes, "LChild;", "request", "(I)Z"), ("LBase;", 1)
        )

    def test_constructor_is_not_inherited(self):
        self.assertEqual(resolve(self.classes, "LChild;", "<init>", "()V"), ("", 0))

    def test_method_compatibility(self):
        for sig, mode, flags, expected in (
            ("(I)V", 0, 1, "missing"),
            ("(I)Z", 3, 1, "static mismatch"),
            ("(I)Z", 0, 2, "review access"),
            ("(I)Z", 4, 1, "invoke kind mismatch"),
        ):
            with self.subTest(expected=expected):
                self.base.methods["request", "(I)Z"] = flags
                status, _ = member_status(self.classes, "LBase;", "request", sig, mode)
                self.assertEqual(status, expected)

    def test_resource_field_signature(self):
        self.base.fields["test", "[I"] = 9
        self.assertEqual(
            member_status(self.classes, "LBase;", "test", "I", True, True)[0], "missing"
        )

    def test_missing_class(self):
        app, lib = Index(), Index()
        app.classes["LBase;"] = self.base
        app.targets.add("LBase;")
        self.assertEqual(collect(app, lib, {})["types"], [["missing", "LBase;"]])

    def test_callback_requires_both_declaration_and_implementation(self):
        app, lib = Index(), Index()
        impl = Class(1, "", ("LI;",))
        key = ("result", "()V")
        app.classes[MAIN] = impl
        app.targets.add("LI;")
        app.classes["LI;"] = Class(0x601, "", (), {key: 0x401})
        lib.classes["LI;"] = Class(0x601, "", (), {key: 0x401})
        self.assertEqual(collect(app, lib, {})["callbacks"][0][0], "review")
        impl.methods[key] = 1
        self.assertEqual(collect(app, lib, {})["callbacks"][0][0], "ok")
        lib.classes["LI;"].methods.clear()
        self.assertEqual(collect(app, lib, {})["callbacks"][0][0], "review")

    def test_no_gameplay_exclusion_by_prefix(self):
        self.assertFalse(is_game(GAME + "Analytics$$ExternalSyntheticLambda0;"))
        self.assertTrue(is_game(GAME + "jni/AnalyticsUnified;"))
        self.assertTrue(is_game(GAME + "AnalyticsSettings;"))

    def test_omitted_library_definition(self):
        app, lib = Index(), Index()
        lib.classes["Lcom/example/Helper;"] = self.base
        lib.calls.add(("Lcom/example/Helper;", "method", "()V", 0))
        self.assertTrue(collect(app, lib, {})["unresolved_members"])

    def test_separate_ad_targets(self):
        app, lib = Index(), Index()
        ad = "Lcom/safedk/android/internal/DexBridge;"
        app.targets.add(ad)
        lib.targets.add(ad)
        result = collect(app, lib, {})
        self.assertEqual(result["sdk_residue"], [ad])
        self.assertEqual(result["remaining_sdk_edges"], [ad])


class ResourceTest(unittest.TestCase):
    owner = "Lexample/R$styleable;"

    def test_fill_array_data(self):
        code = (0x26, 6, 0, 0x69, 0, 0xE, 0x300, 4, 2, 0, 0x1, 0x7F04, 0x2, 0x101)
        result = styleable_arrays(code, [(self.owner, "Widget", "[I")], self.owner)
        self.assertEqual(result[self.owner, "Widget"], (0x7F040001, 0x1010002))

    def test_filled_new_array(self):
        code = (0x114, 3, 0x101, 0x1024, 0, 1, 0x20C, 0x269, 0, 0xE)
        result = styleable_arrays(code, [(self.owner, "Widget", "[I")], self.owner)
        self.assertEqual(result[self.owner, "Widget"], (0x1010003,))

    def test_unknown_initializer_is_not_executed(self):
        self.assertEqual(styleable_arrays((0x71, 0, 0, 0xE), [], self.owner), {})

    def test_index_resolves_to_expected_attribute(self):
        src = Index()
        src.classes[self.owner] = Class(1, "", (), fields={("My_View", "[I"): 9})
        src.arrays[self.owner, "My_View"] = (1, 2)
        names = {1: "attr/other", 2: "android:attr/text"}
        key = (self.owner, "My_View_android_text")
        for idx, want in [
            (1, "android:attr/text"),
            (0, "attr/other"),
            (-1, None),
            (2, None),
        ]:
            src.static_ints[key] = idx
            self.assertEqual(linked_name(src, names, *key), ("android:attr/text", want))

    def test_invalid_chunk_size(self):
        for data in (b"", bytes(8), b"\x03\x00\x08\x00\x09\0\0\0\0"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                list(chunks(data))


class BuildTest(unittest.TestCase):
    def test_lock_inputs_are_unambiguous(self):
        names = set()
        for lock in ("modules.lock", "classpath.lock", "tools.lock", "preview.lock"):
            for _, name, version, ext, digest in locked_modules(lock):
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
                key = (name, version, ext)
                self.assertNotIn(key, names)
                names.add(key)

    def test_invalid_cache_is_rejected(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("lite.inputs.CACHE", Path(tmp)),
        ):
            (Path(tmp) / "dep.jar").write_bytes(b"broken")
            with self.assertRaises(ValueError):
                fetch("https://example.invalid/dep.jar", "0" * 64)

    def test_resource_and_game_definitions_not_kept(self):
        src = Index()
        game = GAME + "MainActivity;"
        for t in (game, "Lexample/R$id;", "Lexample/Library;", "Lio/sentry/Test;"):
            src.classes[t] = Class(1, "", ())
            src.targets.add(t)
        self.assertEqual(
            set(keep_rules(src, {})),
            {"-dontwarn example.R$id", "-keep class example.Library { *; }"},
        )

    def test_ignore_non_root_dex(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("assets/classes.dex", b"ignored")
            with self.assertRaisesRegex(ValueError, "No DEX"):
                Index().load(p)
