import unittest
from collections import Counter

from lite.game.checks import verify_calls
from lite.game.network import CALLBACK
from lite.game.rules import main_activity, menu
from lite.game.smali import remove_sequence
from lite.game.targets import AD, CMP, COMMS, CRASH, GAME, HELP_DESK, MAIN, STATS
from tests.smali import edit, method


class RuleTest(unittest.TestCase):
    def test_launch_restores_intent_and_optional_request_code(self):
        for owner, name, extra in (
            (HELP_DESK, "startActivity", ""),
            (GAME + "Demo;", "startActivityForResult", "I"),
        ):
            with self.subTest(name=name):
                params = "Landroid/content/Intent;" + extra
                sig = f"safedk_Demo_{name}_new({owner}{params})V"
                target = f"{owner}->{name}({params})V"
                args = "v0, v5, v2" if extra else "v0, v5"
                original = "p0, p1, p2" if extra else "p0, p1"
                code = method(
                    "static " + sig,
                    'const-string v0, "log: ' + target + '"',
                    "if-nez p1, :run",
                    "return-void",
                    ":run",
                    f"invoke-virtual {{{original}}}, {target}",
                    "return-void",
                ) + method(
                    "go()V", f"invoke-static {{{args}}}, {owner}->{sig}", "return-void"
                )
                out = edit(owner, code)
                self.assertNotIn("safedk_", out)
                self.assertIn("if-eqz v5,", out)
                self.assertIn(f"invoke-virtual {{{args}}}, {target}", out)
                for branch in (
                    ":wrong",
                    ":run\ninvoke-static {}, Ltest/Side;->effect()V",
                ):
                    with self.assertRaisesRegex(ValueError, "Unknown SafeDK wrapper"):
                        edit(owner, code.replace("\n:run\n", f"\n{branch}\n"))

    def test_missing_application_entry_point(self):
        t = GAME + "PlagueApplication;"
        wrapped = method(
            "static safedk_Test_onCreate_test(" + t + ")V",
            "invoke-super {p0}, Landroid/app/Application;->onCreate()V",
            "return-void",
        )
        with self.assertRaisesRegex(ValueError, "Missing application entry"):
            edit(t, wrapped)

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
        output = edit(t, code)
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
        self.assertIn("Landroid/util/Log;->" + sig, edit(GAME + "Log;", code))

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
        result = edit(MAIN, code)
        self.assertIn(sig, result)
        self.assertNotIn(STATS, result)
        self.assertIn("return-void", result)

    def test_mission_registration_survives_cleanup(self):
        listener = MAIN[:-1] + "$$ExternalSyntheticLambda42;"
        ctor = "-><init>(Landroid/content/Context;Ljava/lang/String;)V"
        handler = f"{GAME}jni/Main;->setMissionPostHandler({MAIN}Ljava/lang/String;)V"
        code = [
            f"new-instance v1, {CMP}",
            f"invoke-direct {{v1, p0}}, {CMP}-><init>(Landroid/app/Activity;)V",
            f"iput-object v1, p0, {MAIN}->cmpConsent:{CMP}",
            f"new-instance v1, {COMMS}",
            f"invoke-direct {{v1, p0, v6}}, {COMMS}{ctor}",
            f"iput-object v1, p0, {MAIN}->comms:{COMMS}",
            f"new-instance v2, {listener}",
            f"invoke-direct {{v2, p0}}, {listener}-><init>({MAIN})V",
            f"invoke-virtual {{v1, v2}}, {COMMS}->addCallback({CALLBACK})V",
            f"new-instance v2, {STATS}",
            f"invoke-virtual {{p0}}, {MAIN}->getApplicationContext()Landroid/content/Context;",
            "move-result-object v1",
            f"invoke-direct {{v2, v1, v6}}, {STATS}{ctor}",
            f"iput-object v2, p0, {MAIN}->analytics:{STATS}",
            f"invoke-virtual {{v2}}, {STATS}->GetUid()Ljava/lang/String;",
            "move-result-object v3",
            f"invoke-static {{p0, v3}}, {handler}",
        ]
        sig = "onCreate(Landroid/os/Bundle;)V"
        for change in (
            [*code[:-1], "const/4 v6, 0x0", code[-1]],
            [*code[:-2], "move-result-object v30", code[-1]],
        ):
            with self.subTest(change=change[-2]), self.assertRaises(ValueError):
                main_activity(sig, change)
        main_activity(sig, code)
        self.assertEqual(code, [f"invoke-static {{p0, v6}}, {handler}"])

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
