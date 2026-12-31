import io
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from lite.__main__ import execute, parse_args
from lite.analysis.abi import collect
from lite.analysis.dex import Class, Index
from lite.analysis.instructions import instructions
from lite.analysis.platform import host_platform
from lite.archives import dex_names
from lite.game.targets import HELP_DESK, HELPERS, is_external, is_game
from lite.morphe import LITE, NATIVE, sources


class DexTest(unittest.TestCase):
    def test_support_code_comes_from_game_not_dependencies(self):
        self.assertTrue(is_game(HELP_DESK))
        self.assertFalse(is_external(HELP_DESK))
        self.assertFalse(is_game("Lcom/ndemiccreations/supportnexus2/Example;"))
        self.assertTrue(is_external("Lkotlin/UByte;"))
        self.assertFalse(any(map(is_external, HELPERS)))
        candidate = Index()
        candidate.classes[HELP_DESK] = Class(1, "", ())
        result = collect(Index(), candidate, {})
        self.assertEqual(result["unexpected_definitions"], [HELP_DESK])

    def test_back_dispatcher_is_scoped_to_help_desk_inputs(self):
        src = Index()
        activity = "Landroid/app/Activity;"
        dispatcher = "Landroid/window/OnBackInvokedDispatcher;"
        key = ("getOnBackInvokedDispatcher", "()" + dispatcher)
        api = {activity: Class(1, "", ())}
        newer = {
            activity: Class(1, "", (), {key: 1, ("unrelated", "()V"): 1}),
            dispatcher: Class(1, "", ()),
        }
        with patch("lite.analysis.platform.back_api", return_value=newer):
            self.assertIs(host_platform(src, api), api)
            src.classes[HELP_DESK] = Class(1, activity, ())
            merged = host_platform(src, api)
        self.assertIn(dispatcher, merged)
        self.assertEqual(merged[activity].methods, {key: 1})
        self.assertNotIn(dispatcher, api)
        self.assertFalse(api[activity].methods)

    def test_numeric_order_and_nested_assets(self):
        names = ["classes.dex", *(f"classes{i}.dex" for i in range(2, 12))]
        with zipfile.ZipFile(io.BytesIO(), "w") as archive:
            for name in reversed(names):
                archive.writestr(name, b"")
            archive.writestr("assets/classes.dex", b"")
            self.assertEqual(dex_names(archive), names)
            with self.assertRaisesRegex(ValueError, "Unexpected file"):
                dex_names(archive, only_dex=True)

    def test_reject_gaps_duplicates_and_unexpected_numbering(self):
        for extra in (
            "classes.dex",
            "classes0.dex",
            "classes1.dex",
            "classes02.dex",
            "classes3.dex",
        ):
            with (
                self.subTest(extra=extra),
                zipfile.ZipFile(io.BytesIO(), "w") as archive,
            ):
                archive.writestr("classes.dex", b"")
                if extra == "classes.dex":
                    with self.assertWarns(UserWarning):
                        archive.writestr(extra, b"")
                else:
                    archive.writestr(extra, b"")
                with self.assertRaisesRegex(ValueError, "consecutive"):
                    dex_names(archive)

    def test_skip_switch_and_array_payloads(self):
        for payload in (
            (0x100, 1, 0, 0, 0x71, 0),
            (0x200, 1, 0, 0, 0x71, 0),
            (0x300, 1, 3, 0, 0x71, 0),
        ):
            self.assertEqual(
                list(instructions((*payload, 0x0E))), [(len(payload), 0x0E)]
            )

    def test_malformed_code_stops_scan(self):
        for words in ((0x300, 4), (0x100,), (0x6E, 1), (0x300, 4, 1, 0), (0x73,)):
            with self.subTest(words=words), self.assertRaises(ValueError):
                list(instructions(words))

    def test_truncated_header(self):
        with self.assertRaisesRegex(ValueError, "header"):
            Index().read(b"dex\n039\0", False, "classes.dex")

    def test_sdk_only_in_type_table(self):
        candidate = Index()
        candidate.type_ids.add("Lio/sentry/Sentry;")
        result = collect(Index(), candidate, {})
        self.assertEqual(result["sdk_residue"], ["Lio/sentry/Sentry;"])


class PipelineTest(unittest.TestCase):
    def test_morphe_entry_points_are_isolated_before_compilation(self):
        for entry in (None, LITE, NATIVE):
            files = sources(entry)
            self.assertTrue(all(p.is_file() for p in files))
            names = {p.name for p in files}
            self.assertEqual(names & {LITE, NATIVE}, {entry} if entry else set())
            self.assertEqual("Preview.kt" in names, entry != NATIVE)

    def test_build_uses_newly_compiled_dependencies(self):
        with tempfile.TemporaryDirectory() as folder:
            args = parse_args(["build", "game.apk", "--lite-mpp", "--out", folder])
            out = Path(folder)
            (out / "shrunk.zip").write_bytes(b"stale")
            with (
                patch("lite.__main__.Index.game") as game,
                patch("lite.__main__.platform") as api,
                patch("lite.__main__.dependencies.build") as deps,
                patch("lite.__main__.strip.build") as strip,
                patch("lite.__main__.preview.build") as preview,
            ):
                execute(args)
                game.assert_called_once_with(args.apk)
                api.assert_called_once_with()
                candidate, src, sdk = deps.call_args.args
                self.assertNotEqual(candidate, out / "shrunk.zip")
                strip.assert_called_once_with(
                    args.apk, candidate, candidate.parent, src, deps.return_value, sdk
                )
                preview.assert_called_once_with(
                    args.apk, candidate.parent, candidate.parent, lite_mpp=True
                )

    def test_staged_failure_preserves_existing_output(self):
        def broken(out):
            (out / "candidate.zip").write_bytes(b"incomplete")
            raise ValueError("failed")

        with tempfile.TemporaryDirectory() as folder, patch("lite.__main__.run") as run:
            previous = Path(folder) / "candidate.zip"
            previous.write_bytes(b"previous")
            run.side_effect = lambda args, stage: broken(stage)
            with self.assertRaisesRegex(ValueError, "failed"):
                execute(parse_args(["deps", "--out", folder]))
            self.assertEqual(list(previous.parent.iterdir()), [previous])
            self.assertEqual(previous.read_bytes(), b"previous")

    def test_input_conflict_prevents_all_replacements(self):
        def outputs(args, stage):
            (stage / "lite.zip").write_bytes(b"input collision")
            (stage / "lite.json").write_bytes(b"partial")

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("lite.__main__.run", outputs),
        ):
            source = Path(folder) / "lite.zip"
            source.write_bytes(b"original")
            with self.assertRaisesRegex(ValueError, "Conflicting output"):
                execute(
                    parse_args(
                        [
                            "strip",
                            "game.apk",
                            "--candidate",
                            str(source),
                            "--out",
                            folder,
                        ]
                    )
                )
            self.assertEqual(source.read_bytes(), b"original")
            self.assertFalse((source.parent / "lite.json").exists())

    def test_strict_diagnostics_are_retained(self):
        def diagnostic(args, stage):
            (stage / "summary.json").write_text("{}")
            return 2

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("lite.__main__.run", diagnostic),
            redirect_stdout(io.StringIO()),
        ):
            args = parse_args(
                ["verify", "game.apk", "--extended", "--strict", "--out", folder]
            )
            self.assertEqual(execute(args), 2)
            self.assertTrue((Path(folder) / "summary.json").is_file())
