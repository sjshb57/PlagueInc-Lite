import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from lite.game.checks import verify_calls
from lite.game.rules import main_activity, menu, rewrite
from lite.game.smali import remove_sequence
from lite.game.targets import AD, CRASH, GAME, HELP_DESK, MAIN, STATS
from lite.strip import combine


def method(sig, *lines):
    return (
        ".method public "
        + sig
        + "\n    .locals 1\n"
        + "\n".join(lines)
        + "\n.end method\n"
    )


class RuleTest(unittest.TestCase):
    def test_help_desk_launch(self):
        sig = f"safedk_HelpDeskActivity_startActivity_new({HELP_DESK}Landroid/content/Intent;)V"
        call = HELP_DESK + "->startActivity(Landroid/content/Intent;)V"
        code = method(
            "static " + sig,
            "if-nez p1, :run",
            "return-void",
            ":run",
            "invoke-virtual {p0, p1}, " + call,
            "return-void",
        ) + method(
            "open()V",
            "invoke-static {p0, v0}, " + HELP_DESK + "->" + sig,
            "return-void",
        )
        output = rewrite(HELP_DESK, code, Counter())
        self.assertNotIn("safedk_", output)
        self.assertIn("if-eqz v0,", output)
        self.assertIn("invoke-virtual {p0, v0}, " + call, output)

    def test_launcher_preserves_request_code_and_null_guard(self):
        t = GAME + "Demo;"
        sig = f"safedk_Demo_startActivityForResult_new({t}Landroid/content/Intent;I)V"
        call = "->startActivityForResult(Landroid/content/Intent;I)V"
        code = method(
            "static " + sig,
            'const-string v0, "log: ' + call + '"',
            "if-nez p1, :run",
            "return-void",
            ":run",
            "invoke-virtual {p0, p1, p2}, " + t + call,
            "return-void",
        )
        code += method(
            "go()V", "invoke-static {p0, v5, v2}, " + t + "->" + sig, "return-void"
        )
        output = rewrite(t, code, Counter())
        self.assertNotIn("safedk_", output)
        self.assertIn("if-eqz v5,", output)
        self.assertIn("invoke-virtual {p0, v5, v2}, " + t + call, output)
        with self.assertRaises(ValueError):
            rewrite(
                t,
                code.replace(
                    ":run\ninvoke-virtual",
                    ":run\ninvoke-static {}, Ltest/Side;->effect()V\ninvoke-virtual",
                ),
                Counter(),
            )

    def test_rejects_changed_null_branch(self):
        t = GAME + "Demo;"
        sig = f"safedk_Demo_startActivity_new({t}Landroid/content/Intent;)V"
        code = method(
            "static " + sig,
            "if-nez p1, :wrong",
            "return-void",
            ":run",
            "invoke-virtual {p0, p1}, "
            + t
            + "->startActivity(Landroid/content/Intent;)V",
            "return-void",
        )
        with self.assertRaisesRegex(ValueError, "Unknown SafeDK wrapper"):
            rewrite(t, code, Counter())

    def test_missing_application_entry_point(self):
        t = GAME + "PlagueApplication;"
        wrapped = method(
            "static safedk_Test_onCreate_test(" + t + ")V",
            "invoke-super {p0}, Landroid/app/Application;->onCreate()V",
            "return-void",
        )
        with self.assertRaisesRegex(ValueError, "Missing application entry"):
            rewrite(t, wrapped, Counter())

    def test_uid_must_be_a_direct_pass_through(self):
        field = STATS + "->uid:Ljava/lang/String;"
        code = method(
            "constructor <init>(Landroid/content/Context;Ljava/lang/String;)V",
            "iput-object p2, p0, " + field,
            "return-void",
        ) + method(
            "GetUid()Ljava/lang/String;",
            "iget-object v0, p0, " + field,
            "return-object v0",
        )
        self.assertIsNone(rewrite(STATS, code, Counter()))
        for old, new in [
            ("iput-object", "const/4 p2, 0x0\niput-object"),
            ("return-object", "const/4 v0, 0x0\nreturn-object"),
        ]:
            with self.subTest(old=old), self.assertRaisesRegex(ValueError, "UID"):
                rewrite(STATS, code.replace(old, new), Counter())

    def test_app_calls_parent_without_reporting(self):
        t = GAME + "PlagueApplication;"
        sig = "safedk_Test_onCreate_test(" + t + ")V"
        parent = "invoke-super {p0}, Landroid/app/Application;->onCreate()V"
        code = method(
            "static " + sig,
            parent,
            "invoke-static {p0}, " + CRASH + "->init(Landroid/app/Application;)V",
            "return-void",
        )
        code += method(
            "onCreate()V", "invoke-static {p0}, " + t + "->" + sig, "return-void"
        )
        output = rewrite(t, code, Counter())
        self.assertIn(parent, output)
        self.assertNotIn(CRASH, output)
        self.assertNotIn("safedk_", output)

    def test_log_preserves_throwable_overload(self):
        sig = "w(Ljava/lang/String;Ljava/lang/Throwable;)I"
        code = method(
            "static " + sig,
            "invoke-static {p0, p1}, Lio/sentry/android/core/SentryLogcatAdapter;->"
            + sig,
            "move-result v0",
            "return v0",
        )
        self.assertIn(
            "Landroid/util/Log;->" + sig, rewrite(GAME + "Log;", code, Counter())
        )

    def test_native_callback_kept(self):
        sig = "sendAnalytics(Ljava/lang/String;Ljava/lang/String;I)V"
        code = method(
            sig,
            "iget-object p0, p0, " + MAIN + "->analytics:" + STATS,
            "invoke-virtual {p0, p1, p2, p3}, "
            + STATS
            + "->SendUrl(Ljava/lang/String;Ljava/lang/String;I)V",
            "return-void",
        )
        result = rewrite(MAIN, code, Counter())
        self.assertIn(sig, result)
        self.assertNotIn(STATS, result)
        self.assertIn("return-void", result)

    def test_mission_reuses_input_uid(self):
        from lite.game.targets import CMP, COMMS

        listener = MAIN[:-1] + "$$ExternalSyntheticLambda42;"

        code = [
            "new-instance v1, " + CMP,
            "invoke-direct {v1, p0}, " + CMP + "-><init>(Landroid/app/Activity;)V",
            "iput-object v1, p0, " + MAIN + "->cmpConsent:" + CMP,
            "new-instance v1, " + COMMS,
            "invoke-direct {v1, p0, v6}, "
            + COMMS
            + "-><init>(Landroid/content/Context;Ljava/lang/String;)V",
            "iput-object v1, p0, " + MAIN + "->comms:" + COMMS,
            "new-instance v2, " + listener,
            "invoke-direct {v2, p0}, " + listener + "-><init>(" + MAIN + ")V",
            "invoke-virtual {v1, v2}, "
            + COMMS
            + "->addCallback("
            + GAME
            + "NdemicComms$OnDataAvailable;)V",
            "new-instance v2, " + STATS,
            "invoke-virtual {p0}, "
            + MAIN
            + "->getApplicationContext()Landroid/content/Context;",
            "move-result-object v1",
            "invoke-direct {v2, v1, v6}, "
            + STATS
            + "-><init>(Landroid/content/Context;Ljava/lang/String;)V",
            "iput-object v2, p0, " + MAIN + "->analytics:" + STATS,
            "invoke-virtual {v2}, " + STATS + "->GetUid()Ljava/lang/String;",
            "move-result-object v3",
            "invoke-static {p0, v3}, "
            + GAME
            + "jni/Main;->setMissionPostHandler("
            + MAIN
            + "Ljava/lang/String;)V",
        ]
        sig = "onCreate(Landroid/os/Bundle;)V"
        with self.assertRaises(ValueError):
            main_activity(sig, [*code[:-1], "const/4 v6, 0x0", code[-1]])
        main_activity(sig, code)
        self.assertIn("{p0, v6}", code[0])
        self.assertNotIn("NdemicComms", "".join(code))
        self.assertNotIn(listener, "".join(code))

    def test_outbreak_keeps_purchase_without_reward(self):
        owner = "menu/LoadoutMenu$ThreeButton"
        code = [
            ".locals 2",
            "sget-object p0, Ltest;->BUTTON1:Ltest;",
            "invoke-virtual {v0}, " + AD + "->showRewardAd()V",
            "sget-object p0, Ltest;->BUTTON2:Ltest;",
            "invoke-virtual {v0}, "
            + GAME
            + "PurchaseManager;->BeginOutbreakPurchaseUx()V",
            "return-void",
        ]
        menu(owner, "tap()V", code)
        self.assertIn("->BUTTON2:", "".join(code))
        self.assertIn("->BeginOutbreakPurchaseUx()V", "".join(code))
        self.assertNotIn(AD, "".join(code))

    def test_unknown_control_flow_is_rejected(self):
        with self.assertRaises(ValueError):
            remove_sequence(["start", ":different", "end"], "start", "end")

    def test_lost_call_is_detected_per_caller(self):
        call = (GAME + "AgeGate;", "check", "()V", 0)
        a = (MAIN, "first", "()V", *call)
        b = (MAIN, "second", "()V", *call)
        with self.assertRaises(ValueError):
            verify_calls(Counter([a, b]), Counter([a, a]))

    def test_dex_combination_excludes_non_dex_files(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "deps.zip"
            result = Path(d) / "lite.zip"
            with zipfile.ZipFile(source, "w") as z:
                z.writestr("classes.dex", b"one")
                z.writestr("classes2.dex", b"two")
                z.writestr("assets/demo.dex", b"ignore")
            host = Path(d) / "classes.dex"
            host.write_bytes(b"host")
            with patch("lite.strip.subprocess.run") as run:
                combine(source, host, result, "classpath")
            self.assertEqual(
                [p.name for p in run.call_args.args[0][-3:]],
                ["classes.dex", "classes2.dex", "classes3.dex"],
            )
            with zipfile.ZipFile(result) as z:
                self.assertEqual(
                    z.namelist(), ["classes.dex", "classes2.dex", "classes3.dex"]
                )
                self.assertEqual(
                    [z.read(n) for n in z.namelist()], [b"host", b"one", b"two"]
                )
