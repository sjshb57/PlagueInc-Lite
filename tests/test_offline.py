import unittest
from collections import Counter

from lite.game.checks import verify_calls
from lite.game.offline import AGE, PURCHASE, SNAPSHOTS, SOCIAL, hide_buttons
from lite.game.rules import rewrite
from lite.game.targets import GAME, MAIN, is_external, pending
from tests.test_strip import method


def edit(owner, text):
    return rewrite(owner, text, Counter())


class OfflineTest(unittest.TestCase):
    def test_play_types_cannot_enter_dependency_dex(self):
        for t in (
            "Lcom/android/billingclient/api/BillingClient;",
            "Lcom/google/android/gms/games/PlayGames;",
            "Lcom/google/android/play/agesignals/AgeSignalsManager;",
            "Lcom/google/android/datatransport/runtime/TransportRuntime;",
            "Lcom/google/firebase/encoders/Encoder;",
        ):
            self.assertFalse(is_external(t))
            self.assertTrue(pending(t))
            with self.assertRaisesRegex(ValueError, "SDK reference"):
                edit(MAIN, method("other()V", f"new-instance v0, {t}", "return-void"))

    def test_signed_out_callback_runs_once(self):
        action = GAME + "SocialService$BoolAction;"
        source = method(
            "isSignedIn(" + action + ")V",
            "if-nez v0, :query",
            "const/4 p0, 0x0",
            f"invoke-interface {{p1, p0}}, {action}->invoke(Z)V",
            "return-void",
            ":query",
            "invoke-interface {v0}, Lcom/google/android/gms/games/GamesSignInClient;->isAuthenticated()Lcom/google/android/gms/tasks/Task;",
            "return-void",
        )
        result = edit(SOCIAL, source)
        self.assertIn("const/4 p0, 0x0", result)
        self.assertEqual(result.count("->invoke(Z)V"), 1)
        self.assertNotIn("isAuthenticated", result)
        with self.assertRaisesRegex(ValueError, "signed-out"):
            edit(SOCIAL, source.replace("0x0", "0x1"))

    def test_interactive_sign_in_notifies_the_game(self):
        source = method("signInInteractive()V", "return-void") + method(
            "onDisconnected()V",
            "const/4 v0, 0x0",
            *(
                f"iput-object v0, p0, {SOCIAL}->{field}:Lcom/google/android/gms/games/Client;"
                for field in (
                    "achievementsClient",
                    "leaderboardsClient",
                    "gameStatsClient",
                )
            ),
            'const-string v0, ""',
            "const/4 v1, 0x0",
            f"invoke-static {{v1, v0}}, {GAME}jni/Social;->setSignedIn(ZLjava/lang/String;)V",
            "return-void",
        )
        result = edit(SOCIAL, source)
        self.assertIn("->onDisconnected()V", result)
        self.assertIn("->setSignedIn(", result)
        self.assertNotIn("android/gms", result)

    def test_service_failures_are_reported(self):
        sync = edit(
            SNAPSHOTS, method(f"synchronize({GAME}Snapshots$OnSync;)V", "return-void")
        )
        self.assertIn("->NOT_SIGNED_IN:", sync)
        self.assertEqual(sync.count("->onSync("), 1)
        for name in ("requestFriendScores", "requestTopScores"):
            score = edit(SOCIAL, method(name + "(Ljava/lang/String;)V", "return-void"))
            self.assertIn("Scoreboard;->requestFailure(", score)
            self.assertNotIn("requestSuccess", score)
        purchase = edit(
            PURCHASE, method("purchase(Ljava/lang/String;)V", "return-void")
        )
        self.assertIn("->failPendingRequest()V", purchase)

    def test_service_timeout_remains_asynchronous(self):
        source = method(
            "begin(Landroid/content/Context;)V",
            "const-wide/16 v2, 0xfa0",
            "invoke-virtual {v1, v0, v2, v3}, Landroid/os/Handler;->postDelayed(Ljava/lang/Runnable;J)Z",
            "return-void",
        )
        result = edit(AGE, source)
        self.assertIn("invoke-virtual {v1, v0}, Landroid/os/Handler;->post(", result)
        self.assertNotIn("postDelayed", result)

    def test_only_targeted_buttons_are_hidden(self):
        setup = [
            f"sget v2, {GAME}R$id;->restore_purchases:I",
            "new-instance v3, LClick;",
            "invoke-direct {v3, v0}, LClick;-><init>(LMenu;)V",
            "invoke-virtual {v0, v2, v3}, LMenu;->setupButton(ILandroid/view/View$OnClickListener;)V",
        ]
        other = [setup[0].replace("restore_purchases", "sound_button"), *setup[1:]]
        lines = setup + other
        hide_buttons(lines)
        self.assertIn("const/16 v3, 0x8", lines)
        self.assertIn("->setVisibility(I)V", lines[4])
        self.assertEqual(lines[5:], other)
        with self.assertRaisesRegex(ValueError, "button setup"):
            hide_buttons([setup[0], "invoke-static {}, LGame;->save()V", *setup[2:]])

    def test_call_exceptions_do_not_cover_other_callers(self):
        restore = (PURCHASE, "restorePurchases", "()Z", 0)
        verify_calls(Counter([(MAIN, "onResume", "()V", *restore)]), Counter())
        for site in (
            (MAIN, "onCreate", "()V", *restore),
            (SOCIAL, "other", "()V", GAME + "jni/Main;", "save", "()V", 3),
            (MAIN, "onResume", "()V", SOCIAL, "isSignedIn", "()V", 0),
        ):
            with self.assertRaisesRegex(ValueError, "Lost game call"):
                verify_calls(Counter([site]), Counter())
